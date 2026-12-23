# PostgreSQL 15 with PostGIS and pgvector, for the CI and docker-compose.yml.
# Production is Supabase, which brings both extensions.
#
# No official image has the two. This one is the PostGIS image the project already used
# (same PostgreSQL major version and collations, so an existing volume still opens) plus
# the files of the pgvector image for that version. Both come from Google's mirror of
# Docker Hub, because GitHub's runners could not pull from Docker Hub on 2026-12-16, and
# are pinned by digest: to change a tag, change its digest too.
FROM mirror.gcr.io/pgvector/pgvector:0.8.2-pg15@sha256:bd12d6788a617f4147d5a2ae0b56d07921398adabfe5a033bd3f50c245df55a1 AS pgvector

FROM mirror.gcr.io/postgis/postgis:15-3.3@sha256:a2fc46b52819d25add4ed93d3da83e106e17ea3ace6883cce3791631c9820bb2
COPY --from=pgvector /usr/lib/postgresql/15/lib/vector.so /usr/lib/postgresql/15/lib/
COPY --from=pgvector /usr/share/postgresql/15/extension/vector* /usr/share/postgresql/15/extension/
