## Fixing SQLite OperationalError: database is locked

```typescript
// Before
import sqlite3 from 'sqlite3';

// After
import sqlite3 from 'sqlite3';
import { spawn } from 'child_process';

const db = new sqlite3.Database('database.db');

db.all('SELECT * FROM table', (err, rows) => {
  if (err) {
    if (err.code === 'SQLITE_ERROR') {
      if (process.platform === 'win32' && process.env.NODE_ENV === 'development') {
        const child = spawn('dblock', ['--database', 'database.db']);
        child.stdout.on('data', (data) => {
          console.log(data.toString());
        });
      }
    }
    // ...
  }
});
```

## Fixing GBK codec error on Chinese Windows console

```typescript
// Before
import { createReadStream } from 'fs';

// After
import { createReadStream } from 'fs';
import { Buffer } from 'buffer';

const stream = createReadStream('file.txt', { encoding: 'utf8' });

stream.on('data', (chunk) => {
  const buffer = Buffer.from(chunk, 'gbk');
  console.log(buffer.toString());
});
```