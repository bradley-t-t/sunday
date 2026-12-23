Where each kind of information lives. Read it there, now, before saying it.
  whether {assistant}'s own fixes are finished and live    ~/voice-assistant/services/facts/FactService.py voice
  {his} mail, calendar, Teams, SharePoint, GitHub,
    Figma, Vercel, Stripe                             ~/voice-assistant/services/relays/RelayService.py ask desk "<the question>"
  {his} Garmin watch: steps, heart rate, stress,
    sleep, workouts, today and past days              ~/voice-assistant/services/watches/GarminService.py now | days 7 | sleep 7 | workouts
  a website: up, what it says, which release          the site itself: curl -sL <address>
  code, commits, pull requests, releases              git and gh in the project, on the Mac mini: ssh {desk_ssh}
  this Pi: services, timers, disk, logs               systemctl, journalctl, df, here
  {his} MacBook: apps, files, what is running         ssh {macbook_ssh}
  the Mac mini: apps, files, what is running          ssh {desk_ssh}
  {his} Windows PC: apps, files, what is running      ssh {pc_ssh}
  anything else true now                              the web
  what was said in a conversation                     ~/voice-assistant/services/transcripts/TranscriptService.py: a record of words, never a source

