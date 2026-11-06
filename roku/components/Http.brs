' A request with the sign-in cookie; the cookies a sign-in sets come back as one "name=value; name=value" string.
function fetch(req as Object) as Object
    out = { id: req.id, key: req.key, code: 0, body: invalid, cookies: "" }
    xfer = CreateObject("roUrlTransfer")
    port = CreateObject("roMessagePort")
    xfer.SetMessagePort(port)
    xfer.SetUrl(req.url)
    xfer.SetCertificatesFile("common:/certs/ca-bundle.crt")
    xfer.InitClientCertificates()
    xfer.RetainBodyOnError(true)
    xfer.AddHeader("Accept", "application/json")
    xfer.AddHeader("User-Agent", "EncoreTVRoku/1.0")
    if req.cookie <> invalid and req.cookie <> "" then xfer.AddHeader("Cookie", req.cookie)
    timeout = 30000
    if req.timeout <> invalid then timeout = req.timeout
    if req.method = "POST" then
        xfer.AddHeader("Content-Type", "application/json")
        body = "{}"
        if req.body <> invalid then body = FormatJson(req.body)
        started = xfer.AsyncPostFromString(body)
    else
        started = xfer.AsyncGetToString()
    end if
    if not started then return out
    msg = wait(timeout, port)
    if type(msg) <> "roUrlEvent" then
        xfer.AsyncCancel()
        return out
    end if
    out.code = msg.GetResponseCode()
    text = msg.GetString()
    if text <> invalid and text <> "" then out.body = ParseJson(text)
    jar = []
    for each h in msg.GetResponseHeadersArray()
        for each k in h
            if LCase(k) = "set-cookie" then jar.Push(h[k].Split(";")[0])
        end for
    end for
    out.cookies = jar.Join("; ")
    return out
end function
