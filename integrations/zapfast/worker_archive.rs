//! Downloads use the captured protobuf, independent from later WhatsApp deletions.
use super::*;
impl Worker {
    pub(super) fn capture_pending_media(&mut self) {
        use crate::futuro_archive as archive;
        if !archive::enabled(){return;}
        let Some(client)=self.client.clone()else{return;};
        static ACTIVE:std::sync::OnceLock<std::sync::Mutex<std::collections::HashSet<PathBuf>>>=std::sync::OnceLock::new();
        let active=ACTIVE.get_or_init(Default::default);
        for (path,job) in archive::pending(&self.me()) {
            let Ok(mut guard)=active.lock()else{return;};
            if guard.len()>=4 {break;}
            if !guard.insert(path.clone()){continue;}
            drop(guard);
            let client=client.clone();
            tokio::spawn(async move {
                let result:Result<(),String>=async {
                    let raw=archive::raw(&job).map_err(|_|"Captured download keys unavailable")?;
                    let message=wa::Message::decode_from_slice(&raw).map_err(|_|"Captured message invalid")?;
                    let base=message.get_base_message();
                    let mut files:Vec<(Box<dyn Downloadable+Send+Sync>,String,Option<String>)>=Vec::new();
                    if let Some(m)=base.image_message.as_option(){files.push((Box::new(m.clone()),m.mimetype.clone().unwrap_or_default(),None));}
                    if let Some(m)=base.video_message.as_option().or(base.ptv_message.as_option()){files.push((Box::new(m.clone()),m.mimetype.clone().unwrap_or_default(),None));}
                    if let Some(m)=base.audio_message.as_option(){files.push((Box::new(m.clone()),m.mimetype.clone().unwrap_or_default(),None));}
                    if let Some(m)=base.document_message.as_option(){files.push((Box::new(m.clone()),m.mimetype.clone().unwrap_or_default(),m.file_name.clone()));}
                    if let Some(m)=sticker_of(base){files.push((Box::new(m.clone()),m.mimetype.clone().unwrap_or_default(),None));}
                    for card in 0..100 {let Some(m)=interactive::image_at(base,Some(card))else{break;};files.push((Box::new(m.clone()),m.mimetype.clone().unwrap_or_default(),None));}
                    let dir=archive::root().join("descargas");
                    for (index,(downloadable,mime,name)) in files.into_iter().enumerate(){
                        let extension=mime_guess2::get_mime_extensions_str(&mime).and_then(|s|s.first()).copied().unwrap_or("bin");
                        let stem=path.file_stem().and_then(|s|s.to_str()).ok_or("Invalid queued file")?;
                        let target=dir.join(format!("{stem}-{index}.{extension}"));
                        let timeout=attachment_deadline(downloadable.file_length());
                        let file=tokio::time::timeout(timeout,download_attachment(&client,&*downloadable,&dir,&target,u64::MAX)).await.map_err(|_|"Archive download timed out")??;
                        let capture_job=job.clone();let capture_file=file.clone();
                        tokio::task::spawn_blocking(move||archive::file(&capture_job,&capture_file,&mime,name.as_deref())).await.map_err(|_|"Archive transfer stopped")?.map_err(|_|"Archive transfer pending")?;
                        let _=tokio::fs::remove_file(file).await;
                    }
                    archive::finish(&path).map_err(|_|"Archive acknowledgement pending")?;
                    Ok(())
                }.await;
                if result.is_err(){let _=archive::retry(&path,&job);let _=archive::spool(&serde_json::json!({"v":1,"kind":"media_error","account":job.account,"chat":job.chat,"id":job.id}));log::warn!("Archive media download pending; original keys retained");}
                if let Ok(mut guard)=active.lock(){guard.remove(&path);}
            });
        }
    }
}
