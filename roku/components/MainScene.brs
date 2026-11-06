' Encore TV on a Roku (docs/encore-tv.md "Encore TV on a Roku"; the owner's pick, 2026-11-06): this TV as a screen of
' your Encore TV server. Movies, shows and videos are picked on a phone (Play from your phone) and play here, from the
' server only, as on the Android TV app; where you are goes back to the server (Continue watching, Trakt, stats).

sub init()
    m.big = m.top.findNode("big")
    m.note = m.top.findNode("note")
    m.small = m.top.findNode("small")
    m.video = m.top.findNode("video")
    m.tick = m.top.findNode("tick")
    m.codeTick = m.top.findNode("codeTick")
    m.reg = CreateObject("roRegistrySection", "encore")
    di = CreateObject("roDeviceInfo")
    m.name = di.GetFriendlyName()
    if m.name = invalid or m.name = "" then m.name = "Roku"
    m.sid = m.reg.Read("sid")
    if m.sid = "" then
        m.sid = "roku" + Left(di.GetRandomUUID().Replace("-", ""), 24)
        m.reg.Write("sid", m.sid)
        m.reg.Flush()
    end if
    m.server = m.reg.Read("server")
    m.cookie = m.reg.Read("cookie")
    m.tasks = {}
    m.seq = 0
    m.checking = false
    m.current = invalid
    m.beats = 0
    m.captionsWas = invalid
    m.video.observeField("state", "onVideoState")
    m.tick.observeField("fire", "onTick")
    m.codeTick.observeField("fire", "onCodeTick")
    m.top.setFocus(true)
    if m.server = "" then
        askServer("")
    else if m.cookie = "" then
        signIn()
    else
        ready()
    end if
end sub

' ------------------------------------------------------------------ talking to the server
sub request(id as String, method as String, path as String, body = invalid as Dynamic, timeout = 30000 as Integer)
    m.seq = m.seq + 1
    key = id + "#" + m.seq.ToStr()
    t = CreateObject("roSGNode", "Api")
    t.observeField("response", "onResponse")
    t.request = { id: id, key: key, method: method, url: m.server + path, body: body, cookie: m.cookie, timeout: timeout }
    m.tasks[key] = t   ' (kept until it answers: a task nothing holds can go while it runs)
    t.control = "RUN"
end sub

sub onResponse(e as Object)
    r = e.getData()
    m.tasks.Delete(r.key)
    if r.id = "state" then
        onServerChecked(r)
    else if r.id = "code" then
        onCode(r)
    else if r.id = "check" then
        onCheck(r)
    else if r.id = "plan" then
        onPlan(r)
    end if
end sub

sub show(big as String, note as String, small = "" as String)
    m.big.text = big
    m.note.text = note
    m.small.text = small
end sub

' ------------------------------------------------------------------ the server's address (once)
sub askServer(why as String)
    d = CreateObject("roSGNode", "StandardKeyboardDialog")
    d.title = "Your Encore TV server"
    msg = ["Its address on your home network, as the Encore TV app on your phone finds it, for example http://192.168.1.20:8082"]
    if why <> "" then msg.Unshift(why)
    d.message = msg
    d.text = m.server
    if d.text = "" then d.text = "http://"
    d.buttons = ["Connect"]
    d.observeField("buttonSelected", "onServerTyped")
    m.top.dialog = d
    show("", "")
end sub

sub onServerTyped(e as Object)
    d = e.getRoSGNode()
    url = d.text.Trim()
    m.top.dialog.close = true
    while Right(url, 1) = "/"
        url = Left(url, Len(url) - 1)
    end while
    if Left(url, 7) <> "http://" and Left(url, 8) <> "https://" then url = "http://" + url
    m.server = url
    show("Connecting", m.server)
    request("state", "GET", "/api/auth/state", invalid, 10000)
end sub

sub onServerChecked(r as Object)
    if r.code <> 200 or r.body = invalid then
        askServer("Encore TV didn't answer at that address.")
        return
    end if
    m.reg.Write("server", m.server)
    m.reg.Flush()
    signIn()
end sub

' ------------------------------------------------------------------ signing in with a code
sub signIn()
    m.cookie = ""
    m.reg.Delete("cookie")
    m.reg.Flush()
    show("", "Getting a code")
    request("code", "POST", "/api/auth/tv-code", {})
end sub

sub onCode(r as Object)
    if r.code <> 200 or r.body = invalid then
        show("", "Couldn't get a code from " + m.server + ". Press OK to try again.", "* to change the server")
        m.state = "nocode"
        return
    end if
    m.poll = r.body.poll
    m.state = "code"
    show(r.body.code, "On your phone, open Encore TV, then Account, then Link a TV, and type this code.", m.server)
    m.codeTick.control = "start"
end sub

sub onCodeTick()
    if m.state = "code" and not m.checking then
        m.checking = true
        request("check", "POST", "/api/auth/tv-code/check", { poll: m.poll }, 10000)
    end if
end sub

sub onCheck(r as Object)
    m.checking = false
    if m.state <> "code" then return
    if r.code = 410 then
        m.codeTick.control = "stop"
        signIn()   ' (it ran out: a new one)
    else if r.code = 200 and r.body <> invalid and r.body.waiting = invalid and r.cookies <> "" then
        m.codeTick.control = "stop"
        m.cookie = r.cookies
        m.reg.Write("cookie", m.cookie)
        m.reg.Flush()
        ready()
    end if
end sub

' ------------------------------------------------------------------ a screen, waiting for a phone
sub ready()
    m.state = "ready"
    showReady()
    if m.pollTask <> invalid then m.pollTask.stop = true
    m.pollTask = CreateObject("roSGNode", "Poll")
    m.pollTask.observeField("batch", "onBatch")
    m.pollTask.observeField("signedOut", "onSignedOut")
    m.pollTask.config = { server: m.server, cookie: m.cookie, sid: m.sid, name: m.name }
    m.pollTask.control = "RUN"
    m.tick.control = "start"
end sub

sub showReady()
    show("Ready", "On your phone, open Encore TV, pick a movie, a show or a video, and choose " + Chr(8220) + m.name + Chr(8221) + " to play it here.", m.server + "    * for options")
end sub

sub onSignedOut()
    m.tick.control = "stop"
    stopPlaying(false)
    signIn()
end sub

sub onBatch(e as Object)
    for each c in e.getData().commands
        handle(c)
    end for
end sub

sub handle(c as Object)
    if c.cmd = "play" and c.video <> invalid then
        playItem(c.video, c.at)
    else if c.cmd = "pause" then
        m.video.control = "pause"
    else if c.cmd = "resume" then
        m.video.control = "resume"
    else if c.cmd = "seek" and c.at <> invalid then
        m.video.seek = c.at
    else if c.cmd = "skip" and c.by <> invalid then
        m.video.seek = m.video.position + c.by
    else if c.cmd = "stop" then
        stopPlaying(true)
    end if
    report()
end sub

' ------------------------------------------------------------------ playing
sub playItem(v as Object, at as Dynamic)
    m.want = { video: v, at: at }
    id = v.id
    show("", "Starting " + Chr(8220) + v.title + Chr(8221))
    if Left(id, 2) = "a:" then   ' a movie or an episode: "a:movie:tt123", "a:series:tt123:1:2"
        rest = Mid(id, 3)
        i = Instr(1, rest, ":")
        kind = Left(rest, i - 1)
        item = Mid(rest, i + 1)
        path = "/api/tv/addon/play/" + kind + "/" + item
        if v.version <> invalid and v.version <> "" then path = path + "?v=" + v.version
        request("plan", "GET", path, invalid, 90000)
    else   ' a YouTube video: the server's plan for what a Roku plays (H.264 and AAC)
        request("plan", "GET", "/api/tv/play/" + id + "?caps=h264:1080p60,aac", invalid, 60000)
    end if
end sub

function absolute(url as String) as String
    if Left(url, 4) = "http" then return url
    return m.server + url
end function

function formatOf(plan as Object) as String
    t = LCase(plan.type)
    if t = "dash" then return "dash"
    if t = "hls" then return "hls"
    c = LCase(plan.container)
    if c = "mp4" or c = "m4v" or c = "mov" then return "mp4"
    if c = "mkv" or c = "webm" then return "mkv"
    if plan.mime <> invalid and Instr(1, plan.mime, "mp4") > 0 then return "mp4"
    return "mkv"
end function

sub onPlan(r as Object)
    if m.want = invalid then return
    p = r.body
    if r.code <> 200 or p = invalid or p.url = invalid then
        msg = "That didn't start."
        if p <> invalid and p.error <> invalid then msg = p.error
        show("", msg)
        m.want = invalid
        return
    end if
    v = m.want.video
    c = CreateObject("roSGNode", "ContentNode")
    c.url = absolute(p.url)
    c.streamFormat = formatOf(p)
    c.title = v.title
    c.HttpHeaders = ["Cookie: " + m.cookie]
    at = m.want.at
    if at = invalid and v.pos <> invalid then at = v.pos
    if at <> invalid and at > 5 then c.PlayStart = at
    ' subtitles: the server's (OpenSubtitles checked against this version first when English comes on by itself)
    subs = []
    english = invalid
    if p.subtitles <> invalid then
        for each s in p.subtitles
            if s.url <> invalid then
                track = { Language: s.lang, TrackName: absolute(s.url), Description: s.label }
                subs.Push(track)
                if english = invalid and s.lang <> invalid and Left(LCase(s.lang), 2) = "en" then english = track.TrackName
            end if
        end for
    end if
    if subs.Count() > 0 then c.SubtitleTracks = subs
    m.video.content = c
    m.current = v
    m.lastPos = 0
    if english <> invalid and wantsSubtitles(p) then
        m.captionsWas = m.video.globalCaptionMode
        m.video.globalCaptionMode = "On"
        m.video.subtitleTrack = english
    end if
    m.video.visible = true
    m.video.setFocus(true)
    m.video.control = "play"
    m.want = invalid
    m.beats = 0
end sub

' English subtitles on by themselves: the plan says so ("smart" with sound that isn't English, or an anime on Sub)
function wantsSubtitles(p as Object) as Boolean
    if p.tracks = invalid then return false
    if p.tracks.subs = "en" then return true
    if p.tracks.subs <> "smart" or p.version = invalid then return false
    langs = p.version.audio_langs
    if langs = invalid or langs.Count() = 0 then return p.version.lang = "sub"
    for each l in langs
        if l = "en" then return false
    end for
    return true
end function

sub stopPlaying(save as Boolean)
    if m.current <> invalid and save then savePosition()
    m.video.control = "stop"
    m.video.visible = false
    if m.captionsWas <> invalid then
        m.video.globalCaptionMode = m.captionsWas
        m.captionsWas = invalid
    end if
    m.current = invalid
    request("stopped", "POST", "/api/tv/playing", { device: m.sid, stopped: true })
    if m.state = "ready" then showReady()
    m.top.setFocus(true)
end sub

sub onVideoState(e as Object)
    s = e.getData()
    if s = "finished" then
        if m.current <> invalid then
            request("pos", "POST", "/api/tv/positions", { video: m.current, pos: Int(m.video.duration), dur: Int(m.video.duration) })
        end if
        stopPlaying(false)
    else if s = "error" then
        show("", "This didn't play: " + m.video.errorMsg + " (" + Str(m.video.errorCode).Trim() + ")")
        m.video.visible = false
        m.current = invalid
        m.top.setFocus(true)
    end if
    report()
end sub

' ------------------------------------------------------------------ where you are, to the server
sub report()
    if m.state <> "ready" then return
    st = { pos: 0, dur: 0, playing: false }
    if m.current <> invalid then
        st = { pos: Int(m.video.position), dur: Int(m.video.duration), playing: m.video.state = "playing", video: m.current }
    end if
    request("report", "POST", "/api/tv/screens/" + m.sid + "/state", st, 10000)
end sub

sub savePosition()
    if m.current = invalid then return
    secs = Int(m.video.position)
    if secs <= 0 then return
    request("pos", "POST", "/api/tv/positions", { video: m.current, pos: secs, dur: Int(m.video.duration) })
end sub

sub onTick()
    if m.current = invalid then return
    report()
    m.beats = m.beats + 1
    if m.beats mod 6 = 0 then   ' (every 30 s: what's playing, for stats and the phones' list, and where you are)
        request("beat", "POST", "/api/tv/playing", { device: m.sid, video: m.current, pos: Int(m.video.position), dur: Int(m.video.duration), playing: m.video.state = "playing" })
        savePosition()
    end if
end sub

' ------------------------------------------------------------------ the remote
function onKeyEvent(key as String, press as Boolean) as Boolean
    if not press then return false
    if key = "back" and m.current <> invalid then
        stopPlaying(true)
        return true
    end if
    if key = "OK" and m.state = "nocode" then
        signIn()
        return true
    end if
    if key = "options" and m.current = invalid then
        d = CreateObject("roSGNode", "StandardMessageDialog")
        d.title = "Encore TV"
        d.message = [m.server]
        d.buttons = ["Sign out", "Change server", "Close"]
        d.observeField("buttonSelected", "onOption")
        m.top.dialog = d
        return true
    end if
    return false
end function

sub onOption(e as Object)
    i = e.getData()
    m.top.dialog.close = true
    if i = 0 then
        if m.pollTask <> invalid then m.pollTask.stop = true
        m.tick.control = "stop"
        signIn()
    else if i = 1 then
        if m.pollTask <> invalid then m.pollTask.stop = true
        m.tick.control = "stop"
        m.state = "server"
        askServer("")
    end if
end sub
