"""Command lines: argv flag pairs and ssh commands."""

def cli_pairs(argv, strict=()) -> list:
    """argv taken two at a time, as (flag, value). A last one without a value is dropped, unless it
    is one of the flags in strict: then IndexError."""
    argv = list(argv)
    if len(argv) % 2 and argv[-1] in strict:
        raise IndexError("list index out of range")
    return list(zip(argv[::2], argv[1::2]))


def ssh_argv(host, *remote, batch=True, connect_timeout=8, alive=None, options=()) -> list:
    """The command that runs remote on host. alive is ServerAliveInterval in seconds; options are
    further -o settings, after the rest."""
    settings = ["BatchMode=yes"] if batch else []
    settings.append(f"ConnectTimeout={connect_timeout}")
    if alive is not None:
        settings.append(f"ServerAliveInterval={alive}")
    argv = ["ssh"]
    for setting in (*settings, *options):
        argv += ["-o", setting]
    return [*argv, host, *remote]
