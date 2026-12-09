"""Apply bounded, exact edits to the pinned upstream revision. No user data."""
from pathlib import Path
import shutil
import sys

root = Path(sys.argv[1])
source = Path(__file__).parent

def replace(path, old, new, count=1):
    p = root / path
    text = p.read_text(encoding='utf-8')
    if text.count(old) != count:
        raise RuntimeError('Source anchor changed: ' + path)
    p.write_text(text.replace(old, new), encoding='utf-8')

shutil.copy2(source/'bridge.rs', root/'src/fichador_bridge.rs')
shutil.copy2(source/'worker_bridge.rs', root/'src/backend/worker/fichador_bridge.rs')
replace('src/lib.rs','pub mod backend;','pub mod backend;\npub mod fichador_bridge;')
replace('src/backend.rs','pub enum Command {','pub enum Command {\n    FichadorFile(crate::fichador_bridge::Job),')
replace('src/backend/worker.rs','use std::collections::{BTreeMap, HashMap, HashSet, VecDeque};',
        'mod fichador_bridge;\nuse std::collections::{BTreeMap, HashMap, HashSet, VecDeque};')
replace('src/backend/worker.rs','        match command {\n            Command::FetchBlocklist =>',
        '        match command {\n            Command::FichadorFile(job) => self.send_fichador_file(job),\n            Command::FetchBlocklist =>')
replace('src/backend/worker.rs','            Command::Sent { chat, id, error } => {',
        '            Command::Sent { chat, id, error } => {\n                crate::fichador_bridge::finish(self.dirs.id.as_str(), &chat, &id, error.is_none());')
replace('src/app.rs','        self.handle_events();\n        for uri in',
        '        self.handle_events();\n        crate::fichador_bridge::tick(self, ctx);\n        for uri in')
replace('src/app.rs','        if self.settings.check_for_updates\n',
        '        if !crate::fichador_bridge::enabled() && self.settings.check_for_updates\n')
print('Pinned ZapFast source patched; no session or employee data included')
