//! Durable capture queue. The independent SYSTEM collector owns the private archive.
use std::{fs, io::{Read, Write}, path::{Path, PathBuf}};
use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use serde::{Serialize, Deserialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use crate::model::{Message,Content};

pub fn enabled() -> bool {
    cfg!(windows) && std::env::var_os("ProgramData").is_some_and(|p|
        PathBuf::from(p).join("FuturoArchivo/config.json").is_file())
}
pub fn root() -> PathBuf {
    directories::BaseDirs::new().expect("Windows profile").data_local_dir().join("FuturoArchivo")
}
pub fn hash(data: &[u8]) -> String { Sha256::digest(data).iter().map(|b|format!("{b:02x}")).collect() }

#[cfg(windows)]
fn crypt(bytes: &[u8], decrypt: bool) -> Result<Vec<u8>> {
    use std::ffi::c_void;
    #[repr(C)] struct Blob { len:u32, data:*mut u8 }
    #[link(name="crypt32")]
    unsafe extern "system" {
        fn CryptProtectData(input:*const Blob,description:*const u16,entropy:*const Blob,reserved:*mut c_void,prompt:*mut c_void,flags:u32,out:*mut Blob)->i32;
        fn CryptUnprotectData(input:*const Blob,description:*mut *mut u16,entropy:*const Blob,reserved:*mut c_void,prompt:*mut c_void,flags:u32,out:*mut Blob)->i32;
    }
    #[link(name="kernel32")]
    unsafe extern "system" { fn LocalFree(memory:*mut c_void)->*mut c_void; }
    ensure!(bytes.len() <= u32::MAX as usize,"Event too large");
    let input=Blob{len:bytes.len() as u32,data:bytes.as_ptr() as *mut u8};
    let mut out=Blob{len:0,data:std::ptr::null_mut()};
    let ok=unsafe {if decrypt {CryptUnprotectData(&input,std::ptr::null_mut(),std::ptr::null(),std::ptr::null_mut(),std::ptr::null_mut(),1,&mut out)} else {CryptProtectData(&input,std::ptr::null(),std::ptr::null(),std::ptr::null_mut(),std::ptr::null_mut(),5,&mut out)}};
    ensure!(ok != 0,"Could not protect capture data");
    let result=unsafe {std::slice::from_raw_parts(out.data,out.len as usize).to_vec()};
    unsafe {LocalFree(out.data.cast());}
    Ok(result)
}
#[cfg(not(windows))]
fn crypt(_bytes:&[u8],_decrypt:bool)->Result<Vec<u8>> {anyhow::bail!("Windows DPAPI required")}

fn atomic(path:&Path, bytes:&[u8])->Result<()> {
    fs::create_dir_all(path.parent().context("Capture directory")?)?;
    let mut file=tempfile::NamedTempFile::new_in(path.parent().unwrap())?;
    file.write_all(bytes)?;file.flush()?;file.as_file().sync_all()?;
    file.persist(path).map_err(|e|e.error)?;
    Ok(())
}
pub fn spool_at(base:&Path,event:&Value)->Result<()> {
    let plain=serde_json::to_vec(event)?;
    let file=base.join("pendientes").join(format!("{}.fva",hash(&plain)));
    if !file.exists() {atomic(&file,&crypt(&plain,false)?)?;}
    Ok(())
}
pub fn spool(event:&Value)->Result<()> {spool_at(&root(),event)}

#[derive(Clone,Debug,Serialize,Deserialize)]
pub struct Job { pub account:String,pub chat:String,pub id:String,pub chat_name:String,pub raw:String,pub after:i64 }
pub fn record(account:&str, name:&str, message:&Message, raw:Option<&[u8]>, deleted:&str)->Result<()> {
    if !enabled(){return Ok(());}
    let account=account.split('@').next().unwrap_or(account).split(':').next().unwrap_or(account);
    let account=if account.is_empty(){"cuenta-local"}else{account};
    spool(&json!({"v":1,"kind":"message","account":account,"chat":message.chat,"id":message.id,
        "chat_name":name,"message":message,"deleted":deleted,"raw":raw.map(|v|STANDARD.encode(v))}))?;
    if let Some(raw)=raw.filter(|b|!b.is_empty() && !matches!(&message.content,Content::Text{..}|Content::Revoked)) {
        let job=Job{account:account.into(),chat:message.chat.clone(),id:message.id.clone(),chat_name:name.into(),raw:STANDARD.encode(raw),after:0};
        let id=hash(&serde_json::to_vec(&(account,&job.chat,&job.id,&job.raw))?);
        let path=root().join("medios").join(format!("{id}.job"));
        if !path.exists()&&!root().join("medios").join(format!("{id}.done")).exists(){atomic(&path,&crypt(&serde_json::to_vec(&job)?,false)?)?;}
    }
    if let Some(path)=message.content.media().and_then(|m|m.path.as_ref()) {
        // Do not block the receiver while copying a large downloaded attachment.
        let path=path.clone();let job=Job{account:account.into(),chat:message.chat.clone(),id:message.id.clone(),chat_name:name.into(),raw:String::new(),after:0};
        std::thread::spawn(move||{if let Err(error)=file(&job,&path,"application/octet-stream",None){log::warn!("Archive attachment queue: {error}");}});
    }
    Ok(())
}
pub fn pending(account:&str)->Vec<(PathBuf,Job)> {
    let account=account.split('@').next().unwrap_or(account).split(':').next().unwrap_or(account);
    let Ok(entries)=fs::read_dir(root().join("medios"))else{return Vec::new()};
    entries.flatten().filter_map(|e|{
        let path=e.path();if path.extension()?.to_str()? != "job"||e.metadata().ok()?.len()>32*1024*1024{return None;}
        let job:Job=serde_json::from_slice(&crypt(&fs::read(&path).ok()?,true).ok()?).ok()?;
        (job.account==account && job.after<=crate::util::now()).then_some((path,job))
    }).take(100).collect()
}
pub fn finish(path:&Path)->Result<()> {atomic(&path.with_extension("done"),b"1")?;fs::remove_file(path)?;Ok(())}
pub fn retry(path:&Path,job:&Job)->Result<()> {let mut job=job.clone();job.after=crate::util::now()+60;atomic(path,&crypt(&serde_json::to_vec(&job)?,false)?)?;Ok(())}
pub fn raw(job:&Job)->Result<Vec<u8>> {Ok(STANDARD.decode(&job.raw)?)}
pub fn file(job:&Job,path:&Path,mime:&str,name:Option<&str>)->Result<()> {
    let mut reader=fs::File::open(path)?;let mut sha=Sha256::new();let mut buffer=vec![0;512*1024];
    loop {let n=reader.read(&mut buffer)?;if n==0{break;}sha.update(&buffer[..n]);}
    let digest:String=sha.finalize().iter().map(|b|format!("{b:02x}")).collect();
    let size=reader.metadata()?.len();let parts=size.div_ceil(buffer.len() as u64).max(1);
    ensure!(parts<=100000,"Attachment too large");
    reader=fs::File::open(path)?;
    for part in 0..parts {
        let mut n=0;while n<buffer.len(){let read=reader.read(&mut buffer[n..])?;if read==0{break;}n+=read;}
        spool(&json!({"v":1,"kind":"chunk","account":job.account,"chat":job.chat,"id":job.id,"digest":digest,
            "part":part,"parts":parts,"name":name.unwrap_or_else(||path.file_name().and_then(|s|s.to_str()).unwrap_or("adjunto.bin")),
            "mime":mime,"data":STANDARD.encode(&buffer[..n])}))?;
    }
    Ok(())
}
pub fn tick(app:&mut crate::app::App,ctx:&egui::Context) {
    if !enabled(){return;}
    app.settings.keep_running_in_background=true;
    app.settings.check_for_updates=false;
    app.settings.download_updates_automatically=false;
    ctx.request_repaint_after(std::time::Duration::from_secs(1));
    thread_local! {static LAST:std::cell::Cell<Option<std::time::Instant>>=const{std::cell::Cell::new(None)};}
    LAST.with(|last|{if last.get().is_some_and(|t|t.elapsed()<std::time::Duration::from_secs(5)){return;}last.set(Some(std::time::Instant::now()));for account in &app.accounts {account.backend.send(crate::backend::Command::ArchivePendingMedia);}});
}

#[cfg(all(test,windows))]
mod tests {
    use super::*;
    #[test] fn receiver_content_contract_matches_collector(){
        assert_eq!(serde_json::to_value(crate::model::Content::Revoked).unwrap(),json!({"kind":"revoked"}));
        assert_eq!(serde_json::to_value(crate::model::Content::Text{text:"fixture".into(),preview:None}).unwrap(),json!({"kind":"text","text":"fixture","preview":null}));
    }
    #[test] fn encrypted_queue_is_durable_and_authenticated(){
        let temp=tempfile::tempdir().unwrap();let event=json!({"v":1,"kind":"message","account":"fixture","id":"1","message":{"body":"secreto-fixture"}});
        spool_at(temp.path(),&event).unwrap();spool_at(temp.path(),&event).unwrap();
        let paths:Vec<_>=fs::read_dir(temp.path().join("pendientes")).unwrap().flatten().collect();assert_eq!(paths.len(),1);
        let mut bytes=fs::read(paths[0].path()).unwrap();assert!(!bytes.windows(15).any(|s|s==b"secreto-fixture"));
        assert_eq!(serde_json::from_slice::<Value>(&crypt(&bytes,true).unwrap()).unwrap(),event);
        let last=bytes.len()-1;bytes[last]^=1;assert!(crypt(&bytes,true).is_err());
    }
}
