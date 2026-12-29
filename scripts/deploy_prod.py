"""Deploy the published Eduson main commit from a workstation with Git and SSH."""
import argparse
import base64
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REMOTE = r"""
set -Eeuo pipefail
cd /opt/eduson-prod
exec 9>.deploy.lock
flock -n 9 || { echo "Another release is running"; exit 1; }
unset TAG
old=$(sed -n 's/^TAG=//p' .env)
[[ $old =~ ^[0-9a-f]{7,40}$ ]]
src=source-releases/$old/deploy/docker
services="app worker beat web bot telegram-relay"
check() {
    curl -fsS --max-time 10 https://new.kids-teaching.ru/health |
        python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(d.get("status")!="ok" or d.get("db")!="ok")'
    test "$(curl -sS --max-time 10 -o /dev/null -w '%{http_code}' https://new.kids-teaching.ru/api/auth/me)" = 401
}
echo "Current release: $old. Checking configuration and public endpoints"
docker compose config -q
docker compose ps --status running --services | grep -qx app
docker volume inspect eduson-prod_media >/dev/null
check
for file in server.conf proxy-headers-server.conf; do
    diff -q "$src/nginx/$file" "nginx/$file"
done
mount='      - ./nginx/eduson-main.conf:/etc/nginx/nginx.conf:ro'
cp "$src/compose.prod.yml" "$stage/current"
if grep -Fxq "$mount" compose.yml; then
    grep -qx 'user www-data eduson;' nginx/eduson-main.conf
    grep -Fvx "$mount" compose.yml > "$stage/normalized"
    diff -q "$stage/current" "$stage/normalized"
    cp compose.yml "$stage/current"
fi
diff -q "$stage/current" compose.yml
test "$(df -Pk . | awk 'NR==2 {print $4}')" -gt 4194304
docker compose exec -T web nginx -t
if [[ $mode == check ]]; then
    exit 0
fi
release=source-releases/$tag
mkdir -p "$stage/code"
tar -xzf "$stage/code.tgz" -C "$stage/code"
next=$stage/code/deploy/docker
# Keep server overrides intact. Changes to infrastructure need explicit reconciliation.
for file in compose.prod.yml nginx/server.conf nginx/proxy-headers-server.conf; do
    diff -q "$src/$file" "$next/$file"
done
[[ $tag != "$old" ]] || { echo "Already deployed"; exit 0; }
docker image inspect "eduson-prod:$old" >/dev/null
image=eduson-prod:$tag
echo "Building $image"
docker build --target platform -t "$image" "$stage/code"
docker run --rm --network none --user root "$image" sh -ec '
    grep -qx "user www-data eduson;" /etc/nginx/nginx.conf
    nginx -t'
docker run --rm --network none --user www-data:eduson -v eduson-prod_media:/srv/media:ro "$image" sh -ec '
    find /srv/media ! -readable -print >/tmp/unreadable
    test ! -s /tmp/unreadable'
if [[ $mode == build ]]; then
    exit 0
fi
if [[ -d $release ]]; then
    cmp "$stage/code.tgz" "$release.tgz"
else
    cp "$stage/code.tgz" "$release.tgz"
    mv "$stage/code" "$release"
fi
umask 077
backup=$(mktemp -d "backup/before-$tag.XXXXXXXX")
echo "Backup: $backup"
cp -a .env compose.yml nginx "$backup/"
if [[ -f compose.override.yml ]]; then cp -a compose.override.yml "$backup/"; fi
docker compose exec -T db sh -ec 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$backup/db.dump"
docker compose exec -T db pg_restore -l < "$backup/db.dump" >/dev/null
switch() {
    cp -p "$1" "$stage/env"
    mv "$stage/env" .env
    docker compose up -d --no-deps --wait --wait-timeout 150 app
    docker compose up -d --no-deps --wait --wait-timeout 90 worker beat bot telegram-relay
    docker compose up -d --no-deps --wait --wait-timeout 60 web
    docker compose exec -T web nginx -t
    docker compose exec -T web nginx -s reload
    for attempt in {1..12}; do
        if check; then return 0; fi
        sleep 3
    done
    return 1
}
cp -p .env "$stage/next"
sed -i "s/^TAG=.*/TAG=$tag/" "$stage/next"
echo "Applying migrations"
TAG=$tag docker compose run --rm --no-deps -T migrate
rollback() {
    trap - ERR
    echo "Release failed. Restoring $old; database migrations remain applied." >&2
    switch "$backup/.env"
    exit 1
}
trap rollback ERR
switch "$stage/next"
trap - ERR
echo "Public health and API checks passed: $tag"
"""

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="SSH destination for Eduson production")
    parser.add_argument("--mode", choices=["check", "build", "deploy"], default="check")
    args = parser.parse_args()
    if args.host.startswith("-"):
        parser.error("Invalid SSH destination")

    def run(*cmd, **options):
        return subprocess.run(cmd, cwd=ROOT, check=True, **options)

    ssh = ["ssh", "-o", "BatchMode=yes", args.host]
    run("git", "fetch", "origin", "main")
    tag = run("git", "rev-parse", "FETCH_HEAD", capture_output=True, text=True).stdout.strip()
    if args.mode == "deploy":
        head = run("git", "rev-parse", "HEAD", capture_output=True, text=True).stdout.strip()
        if head != tag or run("git", "status", "--porcelain", capture_output=True).stdout:
            parser.error("Deploy from a clean checkout of the reviewed origin/main commit")
    print(f"{args.mode}: origin/main {tag}", flush=True)
    stage = run(*ssh, "mktemp -d /opt/eduson-prod/.release.XXXXXXXX",
                capture_output=True, text=True).stdout.strip()
    if not re.fullmatch(r"/opt/eduson-prod/\.release\.[a-zA-Z0-9]{8}", stage):
        raise ValueError("Unexpected staging path")
    try:
        if args.mode != "check":
            with tempfile.TemporaryDirectory() as tmp:
                archive = Path(tmp) / "code.tgz"
                run("git", "archive", "--format=tar.gz", "-o", archive, tag)
                run("scp", "-B", archive, f"{args.host}:{stage}/code.tgz")
        encoded = base64.b64encode(REMOTE.encode()).decode()
        run(*ssh, f"echo {encoded} | base64 -d > {stage}/deploy.sh && "
                  f"stage={stage} tag={tag} mode={args.mode} bash {stage}/deploy.sh")
    finally:
        run(*ssh, f"rm -rf -- {stage}")


if __name__ == "__main__":
    main()
