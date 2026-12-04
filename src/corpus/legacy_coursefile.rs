use rusqlite::{Connection, OptionalExtension};
use serde_json::Value;

pub(super) const COURSEFILE_PREFIX: &str = "activity:coursefile:";

pub(super) fn migrate(c: &Connection) -> rusqlite::Result<()> {
    c.execute_batch(
        "CREATE TABLE coursefile_aliases(
           old_ref TEXT PRIMARY KEY, resource_id INTEGER NOT NULL REFERENCES resources(id)
         ) STRICT;
         INSERT INTO coursefile_aliases(old_ref,resource_id)
           SELECT ref,id FROM resources WHERE kind='coursefile' AND ref GLOB 'file:*';
         UPDATE resources SET ref='activity:coursefile:'||substr(ref,6)
           WHERE id IN (SELECT resource_id FROM coursefile_aliases);",
    )?;
    for (table, column) in [
        ("remote_changes", "subject_ref"),
        ("assertions", "subject_ref"),
        ("relations", "left_ref"),
        ("relations", "right_ref"),
        ("search_documents", "subject_ref"),
    ] {
        c.execute_batch(&format!(
            "UPDATE {table} SET {column}=r.ref
               FROM coursefile_aliases a JOIN resources r ON r.id=a.resource_id
              WHERE {table}.{column}=a.old_ref;"
        ))?;
    }
    Ok(())
}

pub(super) fn resolve(c: &Connection, reference: &str) -> rusqlite::Result<Option<String>> {
    c.query_row(
        "SELECT r.ref FROM coursefile_aliases a JOIN resources r ON r.id=a.resource_id
          WHERE a.old_ref=?1 AND NOT EXISTS(SELECT 1 FROM resources WHERE ref=?1)",
        [reference],
        |r| r.get(0),
    )
    .optional()
}

pub(super) enum SourceRefs {
    Canonical,
    Legacy,
}

impl SourceRefs {
    pub(super) fn rewrite(self, source: &mut Value) {
        let (from, to) = match self {
            Self::Canonical => ("file:", COURSEFILE_PREFIX),
            Self::Legacy => (COURSEFILE_PREFIX, "file:"),
        };
        for field in ["activity", "detail"] {
            if let Some(reference) = source.get_mut(field).and_then(|value| value.get_mut("ref"))
                && let Some(id) = reference
                    .as_str()
                    .and_then(|value| value.strip_prefix(from))
            {
                *reference = format!("{to}{id}").into();
            }
        }
    }
}
