sub init()
    m.top.functionName = "loop"
end sub

sub loop()
    c = m.top.config
    url = c.server + "/api/tv/screens/" + c.sid + "/poll?name=" + CreateObject("roUrlTransfer").Escape(c.name)
    n = 0
    while not m.top.stop
        r = fetch({ id: "poll", method: "GET", url: url, cookie: c.cookie, timeout: 35000 })
        if r.code = 401 or r.code = 403 then
            m.top.signedOut = true
            return
        end if
        if r.code = 200 and r.body <> invalid and r.body.commands <> invalid and r.body.commands.Count() > 0 then
            n = n + 1
            m.top.batch = { n: n, commands: r.body.commands }
        else if r.code <> 200 then
            sleep(3000)   ' (the server restarting, the network gone a moment: ask again shortly)
        end if
    end while
end sub
