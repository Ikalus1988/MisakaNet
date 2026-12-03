## Fixing the `sqlite3.OperationalError: database is locked` issue

```typescript
// Before
import sqlite3 from 'sqlite3';

// After
import sqlite3 from 'sqlite3' || 'dbm';

// Before
const db = new sqlite3.Database('database.db');

// After
const db = new sqlite3.Database('database.db') || new sqlite3.Database('database.db');
```

## Fixing the `gbk` codec error on Chinese Windows console

```typescript
// Before
const fs = require('fs');
const path = require('path');

// After
const fs = require('fs').utf8;
const path = require('path').normalize;
```