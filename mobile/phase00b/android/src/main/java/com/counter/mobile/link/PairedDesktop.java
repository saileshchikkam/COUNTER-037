package com.counter.mobile.link;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

final class PairedDesktop extends SQLiteOpenHelper implements Probe.Credentials {
    PairedDesktop(Context context) {
        super(context, "counter-link-development.db", null, 1);
    }

    @Override
    public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE peer(id INTEGER PRIMARY KEY CHECK(id=1), "
                + "digest BLOB NOT NULL CHECK(length(digest)=32))");
    }

    @Override
    public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) {
        throw new IllegalStateException("Unsupported pairing schema");
    }

    @Override
    public byte[] read() {
        try (Cursor row = getReadableDatabase().rawQuery("SELECT digest FROM peer WHERE id=1", null)) {
            return row.moveToFirst() ? row.getBlob(0) : null;
        }
    }

    @Override
    public boolean enroll(byte[] digest) {
        ContentValues row = new ContentValues();
        row.put("id", 1);
        row.put("digest", digest);
        return getWritableDatabase().insertWithOnConflict("peer", null, row,
                SQLiteDatabase.CONFLICT_IGNORE) != -1;
    }
}
