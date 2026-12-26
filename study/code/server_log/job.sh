#!/bin/bash
# CP5-60: the watcher on the log of a real PostgreSQL server (PLAN.md). The server runs only in a Colab machine of our own and only if PGLOG_GO allows it. On every other machine this is a rehearsal without a server.
export PYTHONDONTWRITEBYTECODE=1 PIP_USER=0; T=$(date +%s); LIMIT=2580     # 43 minutes for everything
if [ -d /content ] && python3 -c "import google.colab" 2>/dev/null; then
  [[ "$PGLOG_GO" =~ ^GO\ [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z$ ]] || { echo "HELD: PGLOG_GO is not set, nothing is installed and nothing starts"; exit 3; }
  date -u; uptime; df -h /content | tail -1; grep -m1 'model name' /proc/cpuinfo; [ "$(nproc --all)" -ge 8 ] || { echo "a machine with 8 threads (high memory) is needed"; exit 4; }
  export DEBIAN_FRONTEND=noninteractive; O="-y -qq -o Dpkg::Options::=--force-confold"
  apt-get update -qq > apt.log 2>&1 || sleep 5; apt-get install $O postgresql-common >> apt.log 2>&1 || { sleep 10; apt-get update -qq >> apt.log 2>&1; apt-get install $O postgresql-common >> apt.log 2>&1; }
  sed -ri 's/^#?create_main_cluster.*/create_main_cluster = false/' /etc/postgresql-common/createcluster.conf || exit 1     # the package itself starts no server
  apt-get install $O postgresql >> apt.log 2>&1 || { tail -20 apt.log; exit 1; }
  ls /usr/lib/postgresql/*/bin/postgres || { tail -20 apt.log; exit 1; }; dpkg-query -W 'postgresql-[0-9]*' | tee out/packages.txt
  pip install -q --target "$PWD/site" sqlglot==30.41.0 psycopg2-binary==2.9.13 2>&1 | grep -v -i "resolver\|incompatible"; export PYTHONPATH="$PWD/site:$PYTHONPATH"
  python3 -B -c "import sqlglot, psycopg2; print('sqlglot', sqlglot.__version__, 'psycopg2', psycopg2.__version__); assert sqlglot.__version__ == '30.41.0'" && python3 -B -m pytest -q -p no:cacheprovider tests/test_pgoutput.py || exit 1
  L=$((LIMIT - $(date +%s) + T)); echo "installed after $(($(date +%s) - T)) s"; timeout -k 60 $L python3 -B run.py out --data data --minutes $(((L - 60) / 60)); k=$?
  date -u; uptime
else
  echo "REHEARSAL without a server"; python3 -B run.py out --rehearsal --data data --minutes 9; k=$?
fi
echo "return code: $k"; exit $k
