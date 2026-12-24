#!/usr/bin/env python3
"""Refresh the Supabase MCP sign-in stored in ~/.claude/.credentials.json.

    python3 ~/bin/supabase-mcp-refresh.py [--check]

Without a live sign-in the Supabase tools are missing from a session's tool list. Claude Code stores it
under a hash of the server's settings, so a plugin update can leave the working one under an old key.
This refreshes the newest usable record and writes it to every Supabase key in the file.

JobWatchService.py, in the intelligence repo, runs it when the sign-in has run out. --check reports what
is stored and changes nothing. Prints no secret. Exits 1 when no record can be refreshed, and then the
sign-in has to be granted again in a browser.
"""
import base64
import json
import os
import shutil
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

CRED = os.path.expanduser('~/.claude/.credentials.json')
HELD = CRED + '.supabase-held'
TOKEN_URL = 'https://api.supabase.com/v1/oauth/token'
PROBE_URL = 'https://api.supabase.com/v1/projects'


def load():
    with open(CRED) as f:
        return json.load(f)


def supabase_records(doc):
    return {k: v for k, v in (doc.get('mcpOAuth') or {}).items()
            if 'supabase' in k and isinstance(v, dict)}


def probe(token):
    req = urllib.request.Request(PROBE_URL, headers={
        'Authorization': 'Bearer ' + token, 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, len(json.loads(r.read().decode()))
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception as e:                      # noqa: BLE001
        return type(e).__name__, None


def refresh(rec):
    body = urllib.parse.urlencode({
        'grant_type': 'refresh_token',
        'refresh_token': rec['refreshToken']}).encode()
    basic = base64.b64encode(
        f"{rec['clientId']}:{rec['clientSecret']}".encode()).decode()
    req = urllib.request.Request(TOKEN_URL, data=body, headers={
        'Content-Type': 'application/x-www-form-urlencoded',
        'Authorization': 'Basic ' + basic,
        'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode())


def write_private(path, doc):
    """Writes doc where only the owner can read it, from the first byte on."""
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR), 'w') as f:
        json.dump(doc, f)


def held_records():
    """The records an earlier run got and could not put in the credentials file."""
    try:
        with open(HELD) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def hold(records):
    """Keeps the records beside the credentials file, since the token they replace is already spent."""
    tmp = f'{HELD}.{os.getpid()}'
    try:
        write_private(tmp, records)
        os.replace(tmp, HELD)
        return True
    except OSError:
        return False
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def save(records):
    """Puts the records into the credentials file as it is now, and starts over when Claude Code wrote it
    meanwhile or it can't be read. False when that lasted through every try."""
    tmp = f'{CRED}.{os.getpid()}.tmp'
    try:
        for attempt in range(10):
            if attempt:
                time.sleep(0.5)
            try:
                with open(CRED, 'rb') as f:
                    before = f.read()
                doc = json.loads(before)
                doc.setdefault('mcpOAuth', {}).update(records)
                write_private(tmp, doc)
                with open(CRED, 'rb') as f:
                    if f.read() != before:
                        continue
                os.replace(tmp, CRED)
                return True
            except (OSError, ValueError):
                continue
        return False
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def main():
    check = '--check' in sys.argv[1:]
    if not os.path.exists(CRED):
        print('no credentials file at', CRED)
        return 1
    doc = load()
    recs = supabase_records(doc)
    if not recs:
        print('no supabase mcpOAuth record stored - the authorization has '
              'never been granted on this machine')
        return 1

    for key, rec in held_records().items():
        if (rec.get('expiresAt') or 0) > (recs.get(key, {}).get('expiresAt') or 0):
            recs[key] = rec

    for key, rec in sorted(recs.items()):
        exp = rec.get('expiresAt') or 0
        when = (time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(exp / 1000))
                if exp else 'unset')
        print(f'{key}: accessToken {len(rec.get("accessToken") or "")} chars, '
              f'refreshToken {len(rec.get("refreshToken") or "")} chars, '
              f'expires {when}')

    usable = [r for r in recs.values()
              if r.get('refreshToken') and r.get('clientId')
              and r.get('clientSecret')]
    usable.sort(key=lambda r: r.get('expiresAt') or 0, reverse=True)

    if check:
        for rec in usable[:1]:
            status, count = probe(rec['accessToken'])
            print('stored access token ->', PROBE_URL, '=', status,
                  f'({count} projects)' if count is not None else '')
        return 0 if usable else 1

    if not usable:
        print('no record carries a refresh token and client credentials; the '
              'authorization has to be granted again in a browser')
        return 1

    tok = None
    for rec in usable:
        try:
            tok = refresh(rec)
            break
        except urllib.error.HTTPError as e:
            print('refresh refused:', e.code, e.read(200).decode('utf8', 'replace'))
        except Exception as e:                  # noqa: BLE001
            print('refresh failed:', type(e).__name__, str(e)[:200])
    if not tok or not tok.get('access_token'):
        print('every stored record failed to refresh; the authorization has to '
              'be granted again in a browser')
        return 1

    template = usable[0]
    expires_at = int((time.time() + int(tok.get('expires_in') or 3600)) * 1000)
    fresh = {}
    for key in recs:
        rec = dict(recs[key])
        for field in ('serverName', 'serverUrl', 'clientId', 'clientSecret',
                      'redirectUri', 'discoveryState'):
            rec[field] = template.get(field)
        rec['accessToken'] = tok['access_token']
        rec['refreshToken'] = tok.get('refresh_token') or template['refreshToken']
        rec['expiresAt'] = expires_at
        fresh[key] = rec
    held = hold(fresh)

    backup = CRED + '.bak-' + time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
    shutil.copy2(CRED, backup)
    os.chmod(backup, stat.S_IRUSR | stat.S_IWUSR)
    if not save(fresh):
        print('the credentials file could not be updated, so '
              + (f'the new sign-in waits in {HELD} for the next run' if held else
                 'the new sign-in is lost and may have to be granted again in a browser'))
        return 1
    if held:
        os.remove(HELD)

    status, count = probe(tok['access_token'])
    print(f'refreshed {len(recs)} record(s), expires '
          f'{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(expires_at / 1000))}'
          f'; backup {backup}')
    print('new access token ->', PROBE_URL, '=', status,
          f'({count} projects)' if count is not None else '')
    if status != 200:
        return 1
    print('the tools appear in the NEXT session: a session fixes its tool list '
          'at start, so this run cannot see what it just repaired')
    return 0


if __name__ == '__main__':
    sys.exit(main())
