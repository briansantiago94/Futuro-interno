//! Private Futuro edition: opt-in, per-user file bridge, no network listener.
use std::{cell::RefCell, fs, path::{Path, PathBuf}, time::{Duration, Instant}};
use serde::{Deserialize, Serialize};
use crate::{app::App, backend::{Command, LinkStatus}, model::ChatKind};

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Job {
    pub id: String,
    pub account: String,
    pub chat: String,
    pub file: PathBuf,
    pub sha256: String,
    pub expires_at: i64,
}

pub fn enabled() -> bool { std::env::var("FUTURO_FICHADOR_BRIDGE").as_deref() == Ok("1") }
pub fn root() -> PathBuf {
    directories::BaseDirs::new().expect("user directories").data_local_dir()
        .join("FuturoFichador").join("zapfast-bridge")
}
fn safe_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 80 && id.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-')
}
pub fn atomic(path: &Path, value: &impl Serialize) -> std::io::Result<()> {
    use std::io::Write;
    fs::create_dir_all(path.parent().unwrap())?;
    let mut file = tempfile::NamedTempFile::new_in(path.parent().unwrap())?;
    serde_json::to_writer(&mut file, value)?;
    file.flush()?; file.as_file().sync_all()?;
    file.persist(path).map_err(|e| e.error)?;
    Ok(())
}
pub fn result(job: &Job, status: &str, code: &str, message: Option<&str>) {
    let _ = atomic(&root().join("results").join(format!("{}.json", job.id)),
        &serde_json::json!({"id":job.id,"status":status,"code":code,"message_id":message,"at":crate::util::now()}));
}
pub fn validate(job: &Job) -> Result<(), &'static str> {
    use sha2::{Digest, Sha256};
    let now = crate::util::now();
    let weekday = ((now - 10800).div_euclid(86400) + 3).rem_euclid(7);
    if weekday >= 5 || job.expires_at <= now || job.expires_at - now > 86460 { return Err("outside_business_day"); }
    if !safe_id(&job.id) || !safe_id(&job.account) || job.chat.len() > 150 ||
        !(job.chat.ends_with("@s.whatsapp.net") || job.chat.ends_with("@lid")) { return Err("invalid_target"); }
    let base = fs::canonicalize(root().join("outbox")).map_err(|_| "missing_outbox")?;
    let path = fs::canonicalize(&job.file).map_err(|_| "missing_file")?;
    if !path.starts_with(&base) || path.extension().and_then(|s| s.to_str()) != Some("dat") { return Err("invalid_file"); }
    let meta = fs::metadata(&path).map_err(|_| "missing_file")?;
    if !meta.is_file() || meta.len() == 0 || meta.len() > 16 * 1024 * 1024 { return Err("invalid_size"); }
    let bytes = fs::read(path).map_err(|_| "file_unreadable")?;
    let digest: String = Sha256::digest(&bytes).iter().map(|byte| format!("{byte:02x}")).collect();
    if digest != job.sha256 { return Err("hash_mismatch"); }
    if !bytes.is_ascii() || bytes.split(|b| *b == b'\n').filter(|l| !l.is_empty())
        .any(|line| line.iter().filter(|b| **b == b'\t').count() != 5) { return Err("invalid_dat"); }
    Ok(())
}
pub fn track(job: &Job, message: &str) -> std::io::Result<()> {
    if !safe_id(message) { return Err(std::io::Error::other("invalid message id")); }
    atomic(&root().join("pending").join(format!("{}-{}.json",job.account,message)), job)
}
pub fn finish(account: &str, chat: &str, message: &str, success: bool) {
    if !enabled() || !safe_id(account) || !safe_id(message) { return; }
    let path = root().join("pending").join(format!("{account}-{message}.json"));
    if let Ok(bytes) = fs::read(&path) && let Ok(job) = serde_json::from_slice::<Job>(&bytes)
        && job.account == account && job.chat == chat {
        result(&job, if success {"sent"} else {"uncertain"}, if success {"server_ack"} else {"send_not_confirmed"}, Some(message));
        if success { let _ = fs::remove_file(path); }
    }
}

#[derive(Default)]
struct Bridge { last: Option<Instant> }
thread_local! { static STATE: RefCell<Bridge> = RefCell::new(Bridge::default()); }
pub fn tick(app: &mut App, ctx: &egui::Context) {
    if !enabled() { return; }
    ctx.request_repaint_after(Duration::from_secs(1));
    STATE.with(|cell| {
        let mut state = cell.borrow_mut();
        if state.last.is_some_and(|last| last.elapsed() < Duration::from_secs(1)) { return; }
        state.last = Some(Instant::now());
        let dir = root();
        for sub in ["inbox","outbox","results","claims","pending"] { let _ = fs::create_dir_all(dir.join(sub)); }
        let locked = app.app_lock.is_locked();
        let accounts: Vec<_> = if locked { Vec::new() } else { app.accounts.iter().map(|a| {
            let chats: Vec<_> = a.chats.iter().filter(|c| matches!(c.kind, ChatKind::Direct) && !c.locked && !c.left && !c.read_only)
                .map(|c| serde_json::json!({"id":c.id,"name":c.name})).collect();
            serde_json::json!({"id":a.id.as_str(),"phone":a.me.as_deref().unwrap_or("").split('@').next().unwrap_or("").split(':').next().unwrap_or(""),
                "connected":matches!(a.link,LinkStatus::Connected),"needs_link":matches!(a.link,LinkStatus::Unlinked{..}|LinkStatus::LoggedOut),"chats":chats})
        }).collect() };
        let _ = atomic(&dir.join("status.json"), &serde_json::json!({"bridge":1,"edition":"Futuro","pid":std::process::id(),"at":crate::util::now(),"locked":locked,"accounts":accounts}));
        if locked { return; }
        let Ok(entries) = fs::read_dir(dir.join("inbox")) else { return; };
        for entry in entries.flatten().take(10) {
            let path = entry.path();
            if path.extension().and_then(|s|s.to_str()) != Some("json") {continue;}
            let Ok(meta) = fs::metadata(&path) else {continue;};
            if meta.len() > 16384 {continue;}
            let Ok(bytes) = fs::read(&path) else {continue;};
            let Ok(job) = serde_json::from_slice::<Job>(&bytes) else {continue;};
            if !safe_id(&job.id) || path.file_stem().and_then(|s|s.to_str()) != Some(job.id.as_str()) {continue;}
            if dir.join("claims").join(format!("{}.json",job.id)).exists() { let _=fs::remove_file(&path); continue; }
            if let Err(code) = validate(&job) { result(&job,"failed_before_send",code,None);let _=fs::remove_file(path);continue; }
            let Some(index)=app.accounts.iter().position(|a|a.id.as_str()==job.account) else {result(&job,"failed_before_send","account_missing",None);let _=fs::remove_file(path);continue;};
            if !matches!(app.accounts[index].link,LinkStatus::Connected) { app.actions.push(crate::model::Action::ShowWindow); continue; }
            if !app.accounts[index].chats.iter().any(|c|c.id==job.chat && matches!(c.kind,ChatKind::Direct) && !c.locked && !c.left && !c.read_only) {
                result(&job,"failed_before_send","chat_unavailable",None);let _=fs::remove_file(path);continue;
            }
            let claim=dir.join("claims").join(format!("{}.json",job.id));
            use std::io::Write;
            let Ok(mut file)=fs::OpenOptions::new().create_new(true).write(true).open(claim) else {continue;};
            if serde_json::to_writer(&mut file,&job).is_err() || file.flush().is_err() || file.sync_all().is_err() {continue;}
            app.accounts[index].backend.send(Command::FichadorFile(job));
            let _=fs::remove_file(path);
        }
    });
}
