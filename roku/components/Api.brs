sub init()
    m.top.functionName = "go"
end sub

sub go()
    m.top.response = fetch(m.top.request)
end sub
