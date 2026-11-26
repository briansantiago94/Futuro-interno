"""Cross-language CI proof using events from the compiled Rust producer."""
import json
from pathlib import Path
import sys
import tempfile
from vault import Vault


def verify(paths):
    blobs=[Path(path).read_bytes() for path in paths]
    assert len(blobs)==2
    for order in (blobs,blobs[::-1]):
        with tempfile.TemporaryDirectory() as directory:
            vault=Vault(Path(directory)/'fixture.sqlite3')
            try:
                for blob in order:vault.ingest(blob)
                rows=vault.rows()
                assert len(rows)==1
                assert rows[0]['message']['content']['text']=='native-fixture-secret'
                assert rows[0]['deleted']=='everyone'
            finally:vault.close()
    print('Native DPAPI -> Python collector OK; original preserved in both orders.')


if __name__=='__main__':verify(json.loads(sys.argv[1]))
