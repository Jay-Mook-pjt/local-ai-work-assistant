#!/usr/bin/env bash
# Ops/dev separation PHASE 3: upgrade / rollback / restore rehearsal on an ISOLATED COPY of production.
#
#   scripts/release/rehearse.sh <rehearsal dir with source/ops-*.dump + source/storage> <old package> <new package>
#
# The copy: production's database dump restored into lawa_rh_* on the DEVELOPMENT PostgreSQL (:5433), production's
# storage copied next to it, the old release installed with production's settings except: database, ports
# (127.0.0.1:8104/3104), folders, no SMTP (never sends mail), LLM_UNLOAD_AFTER_JOB=false. Everything runs in the
# no-network sandbox. A rehearsal-only administrator `rhadmin` is added to the COPY (password in <dir>/secrets/, 600)
# because production passwords are never typed. Production itself is only read (ops-snapshot.sh) before and after.
#
# Stages (each timed; results in <dir>/results.tsv):
#   A restore the production backup → B baseline (screens, files, rows) on the old release →
#   C upgrade → D checks + a synthetic meeting analysis → E app-only rollback → F upgrade again →
#   G rollback WITH database + storage restore → H back on the new release (final state for PHASE 4)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/_testlib.sh"
RH="$(cd "${1:?리허설 폴더}" && pwd)"; OLD="$(cd "${2:?이전 패키지}" && pwd)"; NEW="$(cd "${3:?새 패키지}" && pwd)"
DUMP="$(ls "$RH"/source/ops-*.dump | head -1)"; SRC_STORAGE="$RH/source/storage"
[[ -f "$DUMP" && -d "$SRC_STORAGE" ]] || die "source/ops-*.dump 와 source/storage 가 필요합니다"
PROD_ROOT="$(grep -E '^PROD_ROOT=' "$ROOT/.env.dev" | cut -d= -f2-)"
APP="$RH/app"; BP=8104; FP=3104; AUDIO="$ROOT/scripts/release/testdata/synth-meeting.wav"
[[ -e "$APP" ]] && die "이미 리허설한 폴더입니다: $APP"
exec > >(tee -a "$RH/rehearsal.log") 2>&1
D="$RH/checks"; mkdir -p "$D" "$RH/secrets"; chmod 700 "$RH/secrets"
printf 'stage\tseconds\tresult\n' >"$RH/results.tsv"
T_START=0
t0() { T_START=$(date +%s); }
rec() { printf '%s\t%s\t%s\n' "$1" "$(( $(date +%s) - T_START ))" "$2" >>"$RH/results.tsv"; echo "  ⏱ $1: $(( $(date +%s) - T_START ))초 · $2"; }
RC=0
chk() { if "$@"; then echo "  ✓"; else echo "  ✗ 실패: ${*: -3}"; RC=1; fi; }
drive() { "$PY" "$HERE/rc_drive.py" "$@"; }
screens() { drive screens --base "http://127.0.0.1:$FP" --secret "$RH/secrets/rhadmin.txt" --out "$D/$1-screens.json"; }
filecheck() { drive files --env "$APP/.env" --root "$APP" --out "$D/$1-files.json"; }
rows() { drive snapshot --env "$APP/.env" --root "$APP" --out "$D/$1-rows.json"; }
version_is() { local v; v="$(curl -fsS -m 5 "http://127.0.0.1:$BP/api/health" | "$PY" -c 'import json,sys; print(json.load(sys.stdin).get("version"))')"; echo "  health version: $v (기대 $1)"; [[ "$v" == "$1" ]]; }

"$ROOT/scripts/release/ops-snapshot.sh" >"$RH/ops-before-rehearsal.txt"

step "A) 운영 백업 복원 → 격리 복제본 (DB lawa_rh_*, :5433)"; t0
DBNAME="lawa_rh_$(basename "$RH" | tr -c 'a-z0-9\n' '_')"; URL="$(make_db "$DBNAME")"
"$PY" - "$URL" "$DUMP" <<'PY'
import os, subprocess, sys
from sqlalchemy.engine import make_url
u = make_url(sys.argv[1])
subprocess.run(["/opt/homebrew/opt/postgresql@17/bin/pg_restore", "-h", u.host, "-p", str(u.port), "-U", u.username, "-d", u.database,
                "--no-owner", "--no-privileges", "--exit-on-error", sys.argv[2]], env={**os.environ, "PGPASSWORD": u.password}, check=True)
PY
"$PY" - "$PROD_ROOT/.env" "$RH/site.env" "$URL" $BP $FP <<'PY'
import os, sys
src, dst, url, bp, fp = sys.argv[1:6]
drop = ("SMTP_", "DATABASE_URL", "BACKEND_", "FRONTEND_", "CORS_ORIGINS", "STORAGE_DIR", "LOG_DIR", "BACKUP_DIR", "MODELS_DIR",
        "LLM_UNLOAD_AFTER_JOB", "SESSION_COOKIE_NAME", "PROD_ROOT")
keep = [l for l in open(src).read().splitlines() if l.strip() and not l.lstrip().startswith("#") and not l.startswith(drop)]
over = [f"DATABASE_URL={url}", "BACKEND_HOST=127.0.0.1", f"BACKEND_PORT={bp}", "FRONTEND_HOST=127.0.0.1", f"FRONTEND_PORT={fp}",
        f"CORS_ORIGINS=http://127.0.0.1:{fp}", "STORAGE_DIR=storage", "LOG_DIR=logs", "MODELS_DIR=models", "LLM_UNLOAD_AFTER_JOB=false"]
fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write("# PHASE 3 rehearsal copy of production settings (SMTP removed, own database/ports/folders)\n" + "\n".join(keep + over) + "\n")
print("  설정: 운영 설정 키 %d개 유지, SMTP 제거, DB·포트·폴더 교체" % len(keep))
PY
sandbox-exec -f "$SB" "$OLD/install.sh" --target "$APP" --env "$RH/site.env" | grep -E "✅|프런트엔드|⚠️"
cp -Rc "$SRC_STORAGE/." "$APP/storage/"   # contents into the storage folder the install created
rec A "복원·설치 완료 ($(basename "$DUMP"))"
# rows restored == production numbers at backup time
drive snapshot --env "$APP/.env" --root "$APP" --out "$D/A-restored-rows.json" >/dev/null
"$PY" - "$D/A-restored-rows.json" "$RH/source/ops-before.txt" <<'PY' || RC=1
import json, sys
t = json.load(open(sys.argv[1]))["tables"]
want = dict(x.split("=") for x in open(sys.argv[2]).read().split() if "=" in x)
names = {"bg_jobs": "background_jobs"}
bad = [f"{k}: 백업 {v} ≠ 복원 {t.get(names.get(k, k))}" for k, v in want.items() if k != "storage_files" and t.get(names.get(k, k)) != int(v)]
print("  복원 건수 = 백업 시점 운영 건수: " + ("일치 (" + ", ".join(f"{k}={v}" for k, v in want.items()) + ")" if not bad else "불일치 " + "; ".join(bad)))
sys.exit(1 if bad else 0)
PY
(cd "$APP/backend" && APP_ENV_FILE=.env .venv/bin/python - "$RH/secrets/rhadmin.txt" <<'PY'
import os, secrets, sys
from app.core import auth
from app.db.session import SessionLocal
pw = "rh-" + secrets.token_urlsafe(14)
with SessionLocal() as db:
    auth.create_user(db, "rhadmin", pw, role="ADMIN")
fd = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write(f"rhadmin\n{pw}\n")
print("  리허설 전용 관리자 rhadmin 추가 (복제본에만)")
PY
)

step "B) 기준 상태 (이전 버전 $(plutil -extract version raw -o - "$OLD/MANIFEST.json"))"; t0
start_app "$APP" $BP $FP >/dev/null; health_line $BP
chk screens B; chk filecheck B
stop_app "$APP" $BP $FP; rows B
rec B "기준 점검"

step "C) 업그레이드 → $(plutil -extract version raw -o - "$NEW/MANIFEST.json") (중지 → 백업 → 교체 → 마이그레이션 → 시작 → 정상 응답)"; t0
sandbox-exec -f "$SB" "$NEW/upgrade.sh" --target "$APP" --yes | grep -E "현재:|백업:|storage:|옮긴|마이그레이션|schema|✅|참고"
rows C; start_app "$APP" $BP $FP >/dev/null
rec C "업그레이드 + 시작 (서비스 중단 시간에 해당)"

step "D) 업그레이드 후 확인"
chk version_is "$(plutil -extract version raw -o - "$NEW/MANIFEST.json")"
chk drive compare "$D/B-rows.json" "$D/C-rows.json"
chk screens D; chk drive same "$D/B-screens.json" "$D/D-screens.json"
chk filecheck D; chk drive same "$D/B-files.json" "$D/D-files.json"
if ops_busy; then echo "  운영 작업 중 — 합성 회의 분석은 건너뜀"; else
  t0; chk drive e2e --base "http://127.0.0.1:$FP" --root "$APP" --audio "$AUDIO" --secret "$RH/secrets/rhadmin.txt" --state "$D/D-e2e.json" --label 리허설; rec D-analysis "합성 회의 분석·채팅"
fi
screens D2 >/dev/null || true; filecheck D2 >/dev/null || true
stop_app "$APP" $BP $FP

step "E) 앱만 되돌리기 (DB·storage 유지)"; t0
sandbox-exec -f "$SB" "$NEW/rollback.sh" --target "$APP" --yes | grep -E "되돌리기|✅"
start_app "$APP" $BP $FP >/dev/null
rec E "앱만 되돌리기 + 시작"
chk version_is None
chk screens E; chk drive same "$D/D2-screens.json" "$D/E-screens.json"
chk filecheck E; chk drive same "$D/D2-files.json" "$D/E-files.json"
stop_app "$APP" $BP $FP; rows E

step "F) 다시 업그레이드"; t0
sandbox-exec -f "$SB" "$NEW/upgrade.sh" --target "$APP" --yes | grep -E "현재:|✅"
start_app "$APP" $BP $FP >/dev/null; rec F "재업그레이드 + 시작"
chk version_is "$(plutil -extract version raw -o - "$NEW/MANIFEST.json")"
stop_app "$APP" $BP $FP

step "G) DB·storage까지 되돌리기 (업그레이드 직전 백업 복원)"; t0
sandbox-exec -f "$SB" "$NEW/rollback.sh" --target "$APP" --with-db --yes | grep -E "되돌리기|복원|✅"
rows G; start_app "$APP" $BP $FP >/dev/null; rec G "DB·storage 복원 + 앱 되돌리기 + 시작"
chk version_is None
chk drive compare "$D/E-rows.json" "$D/G-rows.json"
chk screens G; chk drive same "$D/E-screens.json" "$D/G-screens.json"
chk filecheck G; chk drive same "$D/E-files.json" "$D/G-files.json"
stop_app "$APP" $BP $FP

step "H) 최종: 새 버전으로 다시 올려 둠"; t0
sandbox-exec -f "$SB" "$NEW/upgrade.sh" --target "$APP" --yes | grep -E "✅"
start_app "$APP" $BP $FP >/dev/null; rec H "최종 업그레이드 + 시작"
chk version_is "$(plutil -extract version raw -o - "$NEW/MANIFEST.json")"
chk screens H; chk drive same "$D/G-screens.json" "$D/H-screens.json"
stop_app "$APP" $BP $FP

"$ROOT/scripts/release/ops-snapshot.sh" >"$RH/ops-after-rehearsal.txt"
if diff -q "$RH/ops-before-rehearsal.txt" "$RH/ops-after-rehearsal.txt" >/dev/null; then echo "운영 DB 건수·파일 수: 변화 없음"; else echo "⚠️ 운영 수치 변화(운영 사용 중일 수 있음):"; diff "$RH/ops-before-rehearsal.txt" "$RH/ops-after-rehearsal.txt" || true; fi
column -t -s $'\t' "$RH/results.tsv"
step "리허설 결과: $([[ $RC == 0 ]] && echo 통과 || echo '실패 항목 있음') · 기록 $RH"
exit $RC
