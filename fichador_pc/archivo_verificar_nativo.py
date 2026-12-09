"""Cross-language CI proof using events from the compiled Rust producer."""
import json
from pathlib import Path
import sys
import tempfile
from archivo_boveda import Vault


def verify(paths):
    blobs=[Path(path).read_bytes() for path in paths]
    assert len(blobs)==4
    for order in (blobs,blobs[::-1]):
        with tempfile.TemporaryDirectory() as directory:
            vault=Vault(Path(directory)/'fixture.sqlite3')
            try:
                for blob in order:vault.ingest(blob)
                rows=vault.rows()
                assert len(rows)==3
                original=next(row for row in rows if row['message']['id']=='native-fixture')
                assert original['message']['content']['text']=='native-fixture-secret'
                assert original['deleted']=='everyone'
                collisions=[row for row in rows if row['message']['id']=='collision-fixture']
                assert {row['chat'] for row in collisions}=={'fixture-a','fixture-b'}
            finally:vault.close()
    print('Native DPAPI -> Python collector OK; original preserved in both orders; chat IDs isolated.')


if __name__=='__main__':verify(json.loads(sys.argv[1]))
