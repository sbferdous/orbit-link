#!/bin/sh
# Run inside a clean container right after installing a package there: does Orbit Link have everything it needs?
# A developer's computer always has more than a new user's: 0.1.6 went out without python3-cryptography this way.
set -eu
D=/usr/share/orbit-link/desktop
python3 -I - "$D" <<'EOF'
import ast, glob, importlib.util, os, sys
folder = sys.argv[1]
own = {os.path.basename(p)[:-3] for p in glob.glob(folder + "/*.py")} | {"orbit_core", "winhost", "psutil"}  # optional, Windows
need = set()
for p in glob.glob(folder + "/*.py"):
    for n in ast.walk(ast.parse(open(p).read())):
        names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module] if isinstance(n, ast.ImportFrom) and n.module else []
        need |= {m.split(".")[0] for m in names}
missing = [m for m in sorted(need - own - set(sys.stdlib_module_names)) if importlib.util.find_spec(m) is None]
sys.exit(f"the package doesn't pull in: {', '.join(missing)}") if missing else print("every library is there")
EOF
export HOME=/tmp/h XDG_RUNTIME_DIR=/tmp/r XDG_CONFIG_HOME=/tmp/h/.config
mkdir -p "$HOME" "$XDG_RUNTIME_DIR" && chmod 700 "$XDG_RUNTIME_DIR"
python3 -I "$D/orbitd.py" >/tmp/log 2>&1 &
for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    sleep 1
    if python3 -I -c 'import socket; socket.create_connection(("127.0.0.1", 47391), 1)' 2>/dev/null; then
        for t in place system cli orbit board player notepad gallery phones; do
            python3 -I "$D/$t.py" --selftest >/tmp/t 2>&1 || { tail -5 /tmp/t; echo "$t doesn't work here"; exit 1; }
        done
        echo "the service runs, the window's parts load"
        exit 0
    fi
done
tail -15 /tmp/log
echo "the service didn't start"
exit 1
