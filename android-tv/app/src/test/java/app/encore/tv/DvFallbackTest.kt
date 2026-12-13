package app.encore.tv

import androidx.media3.common.ColorInfo
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MimeTypes
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Test

/** DvFallback: which Dolby Vision tracks are read as their base layer on a device without a Dolby Vision decoder
 *  (the owner's Pixel, 2026-12-13: 4K releases black with sound). */
class DvFallbackTest {
    private fun dv(codecs: String) = Format.Builder().setSampleMimeType(MimeTypes.VIDEO_DOLBY_VISION).setCodecs(codecs)
        .setWidth(3840).setHeight(2160)
        .setColorInfo(ColorInfo.Builder().setColorSpace(C.COLOR_SPACE_BT2020).setColorTransfer(C.COLOR_TRANSFER_ST2084).build())
        .build()

    @Test
    fun profile7And5BecomeTheirBaseLayer() {
        assertEquals(MimeTypes.VIDEO_H265, DvFallback.baseMime(dv("dvhe.07.06")))   // (UHD Blu-ray remux: HDR10 underneath)
        assertEquals(MimeTypes.VIDEO_H265, DvFallback.baseMime(dv("dvh1.05.06")))   // (WEB-DL "DV": no HDR10 layer)
        val p = DvFallback.plain(dv("dvhe.07.06"))
        assertEquals(MimeTypes.VIDEO_H265, p.sampleMimeType)
        assertNull(p.codecs)
        assertEquals(C.COLOR_TRANSFER_ST2084, p.colorInfo?.colorTransfer)   // (its HDR10 colours kept)
        assertEquals(2160, p.height)
    }

    @Test
    fun whatMedia3PlaysAlreadyIsLeftAlone() {
        for (c in listOf("dvhe.08.06", "dvh1.04.06", "dvav.09.05", "dav1.10.09")) assertNull(c, DvFallback.baseMime(dv(c)))
        val hevc = Format.Builder().setSampleMimeType(MimeTypes.VIDEO_H265).setCodecs("hvc1.2.4.L153").build()
        assertSame(hevc, DvFallback.plain(hevc))
        assertNull(DvFallback.baseMime(dv("")))   // (no profile said: as it was)
    }
}
