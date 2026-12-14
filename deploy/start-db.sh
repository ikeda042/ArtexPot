#!/bin/sh
# Generate secrets once, before handing control to the official MariaDB entrypoint.
set -eu
umask 077
for file in "$MARIADB_PASSWORD_FILE" "$MARIADB_ROOT_PASSWORD_FILE"; do
    if [ ! -s "$file" ]; then
        if [ -d /var/lib/mysql/mysql ]; then
            echo "Missing credentials for an initialized database. Restore its volumes." >&2
            exit 1
        fi
        openssl rand -hex 32 > "$file.new"
        # Each secret lives on a separate volume. Only MariaDB mounts the root volume.
        chmod 0444 "$file.new"
        mv "$file.new" "$file"
    fi
done
exec /usr/local/bin/docker-entrypoint.sh mariadbd "$@"
