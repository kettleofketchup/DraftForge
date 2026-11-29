Every app's migrations up to 0.24.0 are squashed into one or two initial migrations per
app, and the replaced files are deleted. A database at 0.24.0 with no pending migrations
needs nothing: `migrate` records the squashed migrations as applied without running any
SQL. A database older than 0.24.0 cannot migrate on this release; upgrade it to 0.24.0
first (`migrate` on a 0.24.0 checkout), then to this release. A fresh install still gets
the default `DTX` organization.
