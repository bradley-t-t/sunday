Where each kind of information lives. Read it there, now, before saying it.
  preview letters and texted previews sent, any day   ~/voice-assistant/services/facts/FactService.py previews [DAY]
  outreach texts sent, any day                        ~/voice-assistant/services/facts/FactService.py texts [DAY]
  prospects due a preview site                        ~/voice-assistant/services/facts/FactService.py waiting
  whether outreach mail is sending                    ~/voice-assistant/services/facts/FactService.py mailbox
  whether {assistant}'s own fixes are finished and live    ~/voice-assistant/services/facts/FactService.py voice
  {his} mail, calendar, Teams, SharePoint, GitHub,
    Figma, Vercel, Stripe                             ~/voice-assistant/services/relays/RelayService.py ask desk "<the question>"
  a website: up, what it says, which release          the site itself: curl -sL <address>
  code, commits, pull requests, releases              git and gh in the project, on the Mac: ssh {desk_ssh}
  this Pi: services, timers, disk, logs               systemctl, journalctl, df, here
  {his} Mac: apps, files, what is running             ssh {desk_ssh}
  {his} Windows PC: apps, files, what is running      ssh {pc_ssh}
  anything else true now                              the web
  what was said in a conversation                     ~/voice-assistant/services/transcripts/TranscriptService.py: a record of words, never a source

