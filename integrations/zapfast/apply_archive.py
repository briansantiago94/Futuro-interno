"""Extend the pinned Futuro edition; bounded exact replacements, no live data."""
from pathlib import Path
import shutil
import sys

root = Path(sys.argv[1])
source = Path(__file__).parent


def replace(path, old, new):
    file = root / path
    text = file.read_text(encoding='utf-8')
    if text.count(old) != 1:
        raise RuntimeError('Archive anchor changed: ' + path + ' / ' + old[:65])
    file.write_text(text.replace(old, new), encoding='utf-8')


shutil.copy2(source / 'archive_capture.rs', root / 'src/futuro_archive.rs')
shutil.copy2(source / 'worker_archive.rs', root / 'src/backend/worker/futuro_archive.rs')
(root / 'src/bin').mkdir(exist_ok=True)
shutil.copy2(source / 'archive_selftest.rs', root / 'src/bin/futuro-archive-selftest.rs')
replace('src/lib.rs', 'pub mod backend;', 'pub mod backend;\npub mod futuro_archive;')
# The modern instance slot is private to each Windows profile. The old fixed
# port is shared machine-wide and can mistake the OTHER Windows user for us.
# All deployed Futuro editions use the modern slot (ZapFast 0.21.1).
for signature in ('fn legacy_instance_answers_ping() -> bool {', 'fn legacy_instance_answers(verb: &str) -> bool {'):
    replace('src/single_instance.rs', signature, signature+'\n    if crate::futuro_archive::enabled() { return false; }')
replace('src/single_instance.rs', 'fn listen_legacy(commands: Queue, waker: crate::backend::Waker) {',
        'fn listen_legacy(commands: Queue, waker: crate::backend::Waker) {\n    if crate::futuro_archive::enabled() { return; }')
replace('src/backend.rs', 'pub enum Command {', 'pub enum Command {\n    ArchivePendingMedia,')
replace('src/backend/worker.rs', 'mod fichador_bridge;', 'mod fichador_bridge;\nmod futuro_archive;')
replace('src/backend/worker.rs', '        match command {\n            Command::FichadorFile(job)',
        '        match command {\n            Command::ArchivePendingMedia => self.capture_pending_media(),\n            Command::FichadorFile(job)')
replace('src/backend/worker.rs', '''        if self.predates_removal(&message.chat, message.timestamp)
            || self.message_was_removed(&message.chat, &message.id)
        {
            return;
        }''', '''        if self.predates_removal(&message.chat, message.timestamp)
            || self.message_was_removed(&message.chat, &message.id)
        {
            if let Err(error)=self.archive.futuro_record(&message,raw.as_deref(),"local") {
                log::warn!("Could not preserve a removed message: {error}");
            }
            return;
        }''')
replace('src/app.rs', '        crate::fichador_bridge::tick(self, ctx);',
        '        crate::fichador_bridge::tick(self, ctx);\n        crate::futuro_archive::tick(self, ctx);')
replace('src/app.rs', '    pub fn background_frame(&mut self, ctx: &egui::Context) {',
        '    pub fn background_frame(&mut self, ctx: &egui::Context) {\n        crate::futuro_archive::tick(self, ctx);')
replace('src/archive.rs', '        Self::open_with_key(path, &key)\n',
        '        let archive = Self::open_with_key(path, &key)?;\n        archive.futuro_backfill(path)?;\n        Ok(archive)\n')
replace('src/archive.rs', 'impl Archive {', '''impl Archive {
    fn futuro_error(error: impl std::fmt::Display) -> rusqlite::Error {
        rusqlite::Error::SqliteFailure(rusqlite::ffi::Error::new(rusqlite::ffi::SQLITE_IOERR),
            Some(format!("Local archive capture failed: {error}")))
    }
    pub(crate) fn futuro_record(&self, message: &Message, raw: Option<&[u8]>, deleted: &str) -> Result<()> {
        if !crate::futuro_archive::enabled() { return Ok(()); }
        let account = self.meta("me_pn")?.unwrap_or_default();
        let name: String = self.connection.query_row("SELECT name FROM chats WHERE id=?1", [&message.chat], |r|r.get(0)).unwrap_or_else(|_| message.chat.clone());
        crate::futuro_archive::record(&account, &name, message, raw, deleted).map_err(Self::futuro_error)
    }
    fn futuro_backfill(&self, path: &Path) -> Result<()> {
        if !crate::futuro_archive::enabled() { return Ok(()); }
        let marker=crate::futuro_archive::root().join("baseline").join(crate::futuro_archive::hash(path.as_os_str().as_encoded_bytes()));
        if marker.exists() { return Ok(()); }
        let mut cursor=0i64;
        loop {
            let mut statement=self.connection.prepare("SELECT rowid,chat,id FROM messages WHERE rowid>?1 ORDER BY rowid LIMIT 200")?;
            let rows: Vec<(i64,String,String)>=statement.query_map([cursor], |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?)))?.collect::<rusqlite::Result<_>>()?;
            if rows.is_empty(){break;}
            for (rowid,chat,id) in rows {
                if let Some(message)=self.message(&chat,&id)? {self.futuro_record(&message,self.raw(&chat,&id)?.as_deref(),"")?;}
                cursor=rowid;
            }
        }
        std::fs::create_dir_all(marker.parent().unwrap()).map_err(Self::futuro_error)?;
        std::fs::write(marker,b"captured").map_err(Self::futuro_error)?;
        Ok(())
    }
''')
replace('src/archive.rs', '    pub fn insert_message(&self, message: &Message, raw: Option<&[u8]>) -> Result<()> {',
        '    pub fn insert_message(&self, message: &Message, raw: Option<&[u8]>) -> Result<()> {\n        self.futuro_record(message, raw, "")?;')
replace('src/archive.rs', '        let transaction = self.connection.unchecked_transaction()?;\n        let mut deleted = 0;\n        for chat in chats {',
        '''        let mut captured = Vec::new();
        for chat in chats {
            if let Some(message)=self.message(chat,id)? {
                self.futuro_record(&message,self.raw(chat,id)?.as_deref(),"")?;
                captured.push(message);
            }
        }
        let transaction = self.connection.unchecked_transaction()?;
        let mut deleted = 0;
        for chat in chats {''')
replace('src/archive.rs', '        transaction.commit()?;\n        Ok(deleted > 0)',
        '        transaction.commit()?;\n        for message in captured {self.futuro_record(&message,None,"local")?;}\n        Ok(deleted > 0)')
replace('src/archive.rs', '        let changed = self.connection.execute(\n            "UPDATE messages SET content = ?3, edited = ?4 WHERE chat = ?1 AND id = ?2",',
        '''        if let Some(original)=self.message(chat,id)? {self.futuro_record(&original,self.raw(chat,id)?.as_deref(),"")?;}
        let changed = self.connection.execute(
            "UPDATE messages SET content = ?3, edited = ?4 WHERE chat = ?1 AND id = ?2",''')
replace('src/archive.rs', '        if matches!(content, Content::Revoked) {\n            // Deleted for everyone:',
        '''        if let Some(updated)=self.message(chat,id)? {
            self.futuro_record(&updated,self.raw(chat,id)?.as_deref(),if matches!(content,Content::Revoked){"everyone"}else{""})?;
        }
        if matches!(content, Content::Revoked) {
            // Deleted for everyone:''')
print('Private archive hooks applied to isolated source')
