## Fixing the `sqlite3.OperationalError: database is locked` issue

```typescript
// Import required modules
import sqlite3 from 'sqlite3';

// Create a new database connection
const db = new sqlite3.Database('database.db', {
  // Specify the encoding to 'utf8' to avoid the 'gbk' codec error
  encoding: 'utf8',
  // Specify the 'utf8' encoding for the 'sqlite3.OperationalError: database is locked' error
  error: (err) => {
    console.error(err.message);
    // If the database is locked, try to unlock it
    if (err.code === 'DB_LOCK') {
      db.run('UNLOCK', (err) => {
        if (err) {
          console.error(err.message);
        }
      });
    }
  },
});
```

## Fixing the `gbk` codec error

```typescript
// Import required modules
import sqlite3 from 'sqlite3';

// Create a new database connection
const db = new sqlite3.Database('database.db', {
  // Specify the encoding to 'utf8' to avoid the 'gbk' codec error
  encoding: 'utf8',
  // Specify the 'utf8' encoding for the 'sqlite3.OperationalError: database is locked' error
  error: (err) => {
    console.error(err.message);
    // If the database is locked, try to unlock it
    if (err.code === 'DB_LOCK') {
      db.run('UNLOCK', (err) => {
        if (err) {
          console.error(err.message);
        }
      });
    }
  },
  // Specify the 'utf8' encoding for the 'gbk' codec error
  open: (db, callback) => {
    db.run('PRAGMA encoding', 'utf8', (err) => {
      if (err) {
        console.error(err.message);
      }
    });
  },
});
```

## Fixing the `sqlite3.OperationalError: database is locked` issue on Chinese Windows console

```typescript
// Import required modules
import sqlite3 from 'sqlite3';

// Create a new database connection
const db = new sqlite3.Database('database.db', {
  // Specify the encoding to 'utf8' to avoid the 'gbk' codec error
  encoding: 'utf8',
  // Specify the 'utf8' encoding for the 'sqlite3.OperationalError: database is locked' error
  error: (err) => {
    console.error(err.message);
    // If the database is locked, try to unlock it
    if (err.code === 'DB_LOCK') {
      db.run('UNLOCK', (err) => {
        if (err) {
          console.error(err.message);
        }
      });
    }
  },
  // Specify the 'utf8' encoding