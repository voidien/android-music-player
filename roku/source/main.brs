' Encore TV for Roku (docs/encore-tv.md "Encore TV on a Roku"): a screen of your Encore TV server. You pick what to
' watch on your phone (Play from your phone) and it plays here, through the server, as on the Android TV app.
sub Main(args as Dynamic)
    screen = CreateObject("roSGScreen")
    port = CreateObject("roMessagePort")
    screen.setMessagePort(port)
    screen.CreateScene("MainScene")
    screen.show()
    while true
        msg = wait(0, port)
        if type(msg) = "roSGScreenEvent" and msg.isScreenClosed() then return
    end while
end sub
