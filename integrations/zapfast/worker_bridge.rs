//! Calls the existing document preparation and outbound path, preserving native encryption.
use super::*;

impl Worker {
    pub(super) fn send_fichador_file(&mut self, mut job: crate::fichador_bridge::Job) {
        use crate::fichador_bridge as bridge;
        if !bridge::enabled() || job.account != self.dirs.id.as_str() { return; }
        job.chat = self.canonical_str(&job.chat);
        if !self.forward_writable(&job.chat) {
            bridge::result(&job,"failed_before_send","chat_not_writable",None);return;
        }
        let Some(client)=self.connected_client() else {
            bridge::result(&job,"failed_before_send","not_connected",None);return;
        };
        if let Err(code)=bridge::validate(&job) {bridge::result(&job,"failed_before_send",code,None);return;}
        let commands=self.commands.clone();
        let dir=self.dirs.media_cache_dir();
        let me=self.me();
        tokio::spawn(async move {
            let prepared = async {
                let bytes=tokio::fs::read(&job.file).await.map_err(|_|())?;
                let name=job.file.file_name().and_then(|s|s.to_str()).ok_or(())?;
                let document=prepare_document(&client,bytes,"application/octet-stream",Some(name),None).await.map_err(|_|())?;
                quoted_outbound(&client,&job.chat,&me,&dir,document,None,Vec::new(),None).await.map_err(|_|())
            }.await;
            match prepared {
                Ok((row,raw)) => {
                    if let Err(code)=bridge::validate(&job) {bridge::result(&job,"failed_before_send",code,None);return;}
                    if bridge::track(&job,&row.id).is_err() {bridge::result(&job,"failed_before_send","tracking_failed",None);return;}
                    if commands.send(Command::Outbound {chat:job.chat.clone(),row:Box::new(row),raw,turn:None}).is_err() {
                        bridge::result(&job,"failed_before_send","backend_stopped",None);
                    }
                }
                Err(())=>bridge::result(&job,"failed_before_send","preparation_failed",None),
            }
        });
    }
}
