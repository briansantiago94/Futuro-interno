//! CI-only producer. Explicit disposable directory; no client or Windows profile writes.
use anyhow::{Context,Result,ensure};
use serde_json::{Value,json};
use std::path::{Path,PathBuf};
use zapfast::{futuro_archive as archive,model::{Content,Delivery,Message}};

fn capture(base:&Path,message:&Message,deleted:&str)->Result<PathBuf> {
    let event:Value=json!({"v":1,"kind":"message","account":"fixture","chat":message.chat,
        "id":message.id,"chat_name":message.chat,"deleted":deleted,"message":message,"raw":null});
    let bytes=serde_json::to_vec(&event)?;
    let path=base.join("pendientes").join(format!("{}.fva",archive::hash(&bytes)));
    archive::spool_at(base,&event)?;let first=std::fs::read(&path)?;
    archive::spool_at(base,&event)?;
    ensure!(first==std::fs::read(&path)?,"Duplicate capture changed event");
    ensure!(!first.windows(21).any(|s|s==b"native-fixture-secret"),"Plaintext capture");
    Ok(path)
}

fn main()->Result<()> {
    let base=PathBuf::from(std::env::args_os().nth(1).context("Explicit CI fixture directory required")?);
    ensure!(base.is_absolute()&&!base.exists(),"Use a new absolute disposable fixture directory");
    let mut message=Message{id:"native-fixture".into(),chat:"fixture-chat".into(),sender:"fixture".into(),
        sender_name:None,from_me:false,timestamp:100,history_order:None,
        content:Content::Text{text:"native-fixture-secret".into(),preview:None},status:Delivery::None,
        delivered_at:None,read_at:None,quoted:None,reactions:Vec::new(),edited:false,
        mentions:Vec::new(),forwarded:false,thumbnail:None};
    let mut paths=Vec::new();
    paths.push(capture(&base,&message,"")?);
    message.content=Content::Revoked;
    paths.push(capture(&base,&message,"everyone")?);
    message.id="collision-fixture".into();
    for chat in ["fixture-a","fixture-b"] {
        message.chat=chat.into();
        message.content=Content::Text{text:format!("Independent message in {chat}"),preview:None};
        paths.push(capture(&base,&message,"")?);
    }
    println!("{}",serde_json::to_string(&paths)?);
    Ok(())
}
