# Runs on the cube, piped in by deploy-cube.sh: `prepare <KB>` names the folder to send the new agent to, and
# `swap <folder> <files>` changes over to it. /data/sunday/SundayCube.py is a link into agent-1 or agent-2, and Python
# finds services/ beside the file a link points at, so one rename changes the whole agent and a power cut leaves a
# whole one. Everything starts from the last line, so a script cut off on its way here does nothing.
H=/data/sunday
LOG=/tmp/sunday.log
BUSY=/tmp/sunday-swap.pid

in_use() {
    [ -L $H/SundayCube.py ] && ls -l $H/SundayCube.py | awk '{sub("/SundayCube.py$", "", $NF); print $NF}'
}

prepare() {
    if [ -f $BUSY ] && kill -0 "$(cat $BUSY)" 2>/dev/null; then
        echo "an earlier deploy is still checking its agent on the cube" >&2; return 1
    fi
    mkdir -p $H/lib $H/wake || return 1
    old=$(in_use)
    new=agent-1; [ "$old" = agent-1 ] && new=agent-2
    for d in agent-1 agent-2; do [ "$d" = "$old" ] || rm -rf $H/$d; done
    # Room for the new agent, a copy of the old one, and the files on their way into place.
    free=$(python3 -c "import os; s = os.statvfs('$H'); print(s.f_bavail * s.f_frsize // 1024)") || return 1
    if [ "$free" -lt $(($1 * 3)) ]; then
        echo "the cube has $free KB free and the deploy needs $(($1 * 3))" >&2; return 1
    fi
    mkdir $H/$new && echo $new
}

# A connection that drops ends a file early without an error, so every size is compared.
arrived_whole() {
    [ "$(wc -l < $H/$1/files)" -eq "$2" ] || return 1
    while read -r size path; do
        [ "$(wc -c < "$H/$1/$path")" -eq "$size" ] || return 1
    done < $H/$1/files
}

put_files() {
    for f in $H/$1/lib/* $H/$1/wake/*; do
        to=${f%/*}; to=$H/${to##*/}
        cp "$f" $to/.new && mv -f $to/.new "$to/${f##*/}" || return 1
    done
}

point_at() {
    ln -sf $1/SundayCube.py $H/.SundayCube.new && sync && mv -f $H/.SundayCube.new $H/SundayCube.py && sync
}

# Restart, then give the agent a minute to reach the brain. Only the log after the mark counts.
connects() {
    /etc/init.d/S99sunday stop >/dev/null 2>&1; sleep 1
    mark="deploy $$ $1 $(date +%s)"
    echo "$mark" >> $LOG
    /etc/init.d/S99sunday start >/dev/null 2>&1 </dev/null
    tries=30
    while [ $tries -gt 0 ]; do
        sleep 2
        sed -n "/^$mark\$/,\$p" $LOG | grep -q "connected to" && ps w | grep -q "[S]undayCube.py" && return 0
        tries=$((tries - 1))
    done
    return 1
}

swap() {
    # A deploy cut off from here on still ends with an agent that connected, or the old one put back.
    trap : HUP PIPE
    trap 'rm -f $BUSY' EXIT
    echo $$ > $BUSY
    new=$1
    arrived_whole $new "$2" || { echo "the agent did not arrive whole; nothing was changed" >&2; return 1; }
    old=$(in_use)
    if [ -z "$old" ] && [ -f $H/SundayCube.py ]; then
        old=agent-2
        mkdir $H/$old && cp -r $H/SundayCube.py $H/services $H/lib $H/wake $H/$old/ || return 1
    fi
    if put_files $new && point_at $new && connects $new; then
        tail -5 $LOG
        # An agent installed without the two folders has its files straight in /data/sunday.
        rm -rf $H/services $H/cube_audio.py $H/sunday_cube.py
        [ -z "$old" ] || rm -rf $H/$old
        sync
        return 0
    fi
    tail -20 $LOG
    [ -n "$old" ] || { echo "the agent did not connect, and there is no earlier one to put back" >&2; return 1; }
    put_files $old
    point_at $old || { echo "the old agent could not be put back" >&2; return 1; }
    if connects $old; then
        echo "the new agent did not connect; the old one is back" >&2
    else
        echo "the new agent did not connect; the old one is back but has not connected either" >&2
    fi
    return 1
}

"$@"
