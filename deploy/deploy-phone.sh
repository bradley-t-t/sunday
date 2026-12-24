#!/bin/sh
# Runs on the Pi from the repo top (ops/voice-autodeploy.sh). Never touches venv/, state/ or
# car-gateway.log in ~/sunday-phone. Exits non-zero only when a copy failed.
DEST=$HOME/sunday-phone
OLD=$HOME/sunday-car
restart=
failed=
# An install at ~/sunday-car moves across whole, venv/, state/ and the log with it: two gateways can't share
# the one port.
if [ -d "$OLD" ] && [ ! -e "$DEST" ]; then
  sudo systemctl stop sunday-car 2>/dev/null
  mv "$OLD" "$DEST" && rm -f "$DEST/sunday-car.service" "$HOME/voice-assistant/data/car-deployed.sha" && echo "$(date -Is) phone: moved $OLD to $DEST" && restart=1 \
    || { echo "$(date -Is) phone: moving $OLD to $DEST failed"; exit 1; }
fi
modules=
starts=
for f in $(git ls-files phone); do
  case $f in
    phone/*/*.py) modules="$modules $f" ;;
    phone/*.py|phone/requirements.txt) starts="$starts $f" ;;
  esac
done
# The chat engine the gateway runs, which the desktop app shares. It is started
# fresh for each message, so a new copy needs no restart.
for f in $(git ls-files popup/services/chats popup/constants/prompts popup/constants/chats 'popup/utils/chats/*.js'); do
  case $f in */LocalChatService.js|*/ChatHostService.js|*/ChatLinkService.js) continue ;; esac
  case $f in
    */ChatCommandService.js) starts="$f $starts" ;;
    *) modules="$modules $f" ;;
  esac
done
# Files DEST does not have go first, then the changed ones, then the start-up files, and each one only after
# every file it imports, so nothing already there names a file or a function that has not landed: a truck
# command, a chat or the voice server can load it at any moment. A failed copy stops the rest for the same reason.
missing=
for f in $modules; do
  [ -e "$DEST/${f#phone/}" ] || missing="$missing $f"
done
order=$(python3 - $missing $modules $starts <<'ORDER'
import ast, os, re, sys

files = list(dict.fromkeys(sys.argv[1:]))
known, placed = set(files), set()


def imports(f):
    """The files f imports, at the top or inside a function."""
    text = open(f, encoding="utf-8").read()
    if f.endswith(".js"):
        return [os.path.normpath(os.path.join(os.path.dirname(f), r))
                for r in re.findall(r"""require\(\s*["'](\.[^"']+)["']""", text)]
    if not f.endswith(".py"):
        return []
    names = []
    for n in ast.walk(ast.parse(text, f)):
        if isinstance(n, ast.Import):
            names += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.module:
            names += [n.module] + [n.module + "." + a.name for a in n.names]
    return ["phone/" + name.replace(".", "/") + ".py" for name in names]


def place(f):
    if f in placed:
        return
    placed.add(f)
    for d in imports(f):
        if d in known:
            place(d)
    print(f)


for f in files:
    place(f)
ORDER
) || { echo "$(date -Is) phone: the files could not be put in order, so nothing was copied"; exit 1; }
for f in $order; do
  to=${f#phone/}
  cmp -s "$f" "$DEST/$to" && continue
  mkdir -p "$DEST/$(dirname "$to")" && cp "$f" "$DEST/$to" \
    || { echo "$(date -Is) phone: copy of $to failed"; failed=1; break; }
  echo "$(date -Is) phone: updated $to"
  case $f in phone/*.py) restart=1 ;; esac
done
# Code files under constants/, services/ and utils/ that the repo no longer has, then the folders left with nothing but __pycache__.
# Kept after a failed copy: the files still in place may need them.
tracked=$(git ls-files phone | sed 's|^phone/||')
for d in constants services utils; do
  [ -z "$failed" ] || break
  [ -d "$DEST/$d" ] || continue
  for p in $(cd "$DEST" && find "$d" -name __pycache__ -prune -o -name '*.py' -print); do
    printf '%s\n' "$tracked" | grep -qxF "$p" && continue
    rm -f "$DEST/$p" && echo "$(date -Is) phone: removed old $p" && restart=1
  done
  for p in $(cd "$DEST" && find "$d" -mindepth 1 -depth -type d ! -name __pycache__); do
    [ -z "$(ls -A "$DEST/$p" | grep -vx __pycache__)" ] || continue
    rm -rf "$DEST/$p" && echo "$(date -Is) phone: removed empty $p/" && restart=1
  done
done
# The chat engine's files that the repo no longer has.
if [ -z "$failed" ] && [ -d "$DEST/popup" ]; then
  for p in $(cd "$DEST" && find popup -type f -name '*.js'); do
    case " $modules $starts " in *" $p "*) continue ;; esac
    rm -f "$DEST/$p" && echo "$(date -Is) phone: removed old $p"
  done
fi
# The systemd unit, filled in for this user and home, installed when it differs.
unit=$(mktemp)
sed -e "s|@USER@|$(id -un)|g" -e "s|@HOME@|$HOME|g" deploy/sunday-phone.service > "$unit"
if ! cmp -s "$unit" /etc/systemd/system/sunday-phone.service; then
  sudo install -m644 "$unit" /etc/systemd/system/sunday-phone.service && sudo systemctl daemon-reload \
    && echo "$(date -Is) phone: installed sunday-phone.service" && restart=1
fi
rm -f "$unit"
systemctl is-enabled --quiet sunday-phone 2>/dev/null || { sudo systemctl enable sunday-phone && restart=1; }
if [ -f /etc/systemd/system/sunday-car.service ]; then
  sudo systemctl disable --now sunday-car 2>/dev/null
  sudo rm -f /etc/systemd/system/sunday-car.service && sudo systemctl daemon-reload \
    && echo "$(date -Is) phone: removed sunday-car.service" && restart=1
fi
if [ -n "$restart" ]; then
  sudo systemctl restart sunday-phone; echo "$(date -Is) phone: sunday-phone restarted ($(systemctl is-active sunday-phone))"
fi
[ -z "$failed" ]
