//! CI-only producer. No WhatsApp client, account, installation or network.
use anyhow::{Result,ensure};
use serde_json::json;
use zapfast::{futuro_archive as archive,model::Content};
fn main()->Result<()> {
    let text=Content::Text{text:"native-fixture-secret".into(),preview:None};
    let mut event=json!({"v":1,"kind":"message","account":"fixture","id":"native-fixture",
        "chat_name":"Native fixture","deleted":"","message":{"id":"native-fixture",
        "chat":"fixture-chat","sender":"fixture","timestamp":100,"from_me":false,"content":text}});
    let mut paths=Vec::new();
    for deleted in [false,true] {
        if deleted {event["message"]["content"]=serde_json::to_value(Content::Revoked)?;event["deleted"]=json!("everyone");}
        let bytes=serde_json::to_vec(&event)?;
        let path=archive::root().join("pendientes").join(format!("{}.fva",archive::hash(&bytes)));
        archive::spool(&event)?;let first=std::fs::read(&path)?;
        archive::spool(&event)?;ensure!(first==std::fs::read(&path)?,"Duplicate capture changed event");
        ensure!(!first.windows(21).any(|s|s==b"native-fixture-secret"),"Plaintext capture");
        paths.push(path);
    }
    println!("{}",serde_json::to_string(&paths)?);
    Ok(())
}
