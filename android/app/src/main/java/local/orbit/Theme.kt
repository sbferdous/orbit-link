package local.orbit

import android.content.Context
import android.media.AudioAttributes
import android.os.VibrationAttributes
import android.os.VibrationEffect
import android.os.Vibrator
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedback
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.edit

/** Orbit's one look (Graphite) in one mode. The laptop app uses the same colours. */
data class Look(
    val dark: Boolean,
    val bg: Color, val card: Color, val card2: Color, val line: Color,
    val ink: Color, val muted: Color,
    val accent: Color, val onAccent: Color, val accentInk: Color,
    val ok: Color, val bad: Color,
    val nav: Color, val pill: Color, val pillInk: Color,
    val sans: FontFamily, val mono: FontFamily, val radius: Dp,
)

@OptIn(androidx.compose.ui.text.ExperimentalTextApi::class)
private fun variable(res: Int) = FontFamily((400..700 step 100).map {
    Font(res, FontWeight(it), variationSettings = FontVariation.Settings(FontVariation.weight(it)))
})

private val manrope = variable(R.font.manrope)
private val jbMono = variable(R.font.jetbrains_mono)

// Light is warm grey, never pure white, so it isn't blinding next to dark apps.
private val DARK = Look(true, Color(0xFF111214), Color(0xFF1A1B1E), Color(0xFF222428), Color(0xFF2A2C30),
    Color(0xFFECECEC), Color(0xFF8D9096), Color(0xFFFF5A1F), Color(0xFF111111), Color(0xFFFF7A45),
    Color(0xFF4ADE80), Color(0xFFFF5A5A), Color(0xFF111214), Color(0xFF2A2C30), Color.White,
    manrope, jbMono, 14.dp)
private val LIGHT = Look(false, Color(0xFFE4E3DF), Color(0xFFEEEDE9), Color(0xFFDCDBD6), Color(0xFFD4D3CE),
    Color(0xFF1C1C1B), Color(0xFF5F6064), Color(0xFFFF5A1F), Color(0xFF111111), Color(0xFFC8410C),
    Color(0xFF15803D), Color(0xFFD92D20), Color(0xFFE4E3DF), Color(0xFFD4D3CE), Color(0xFF1C1C1B),
    manrope, jbMono, 14.dp)
val MODES = listOf("system", "light", "dark")
val WASHES = listOf("music", "wallpaper", "plain")

/** The active look. Names kept from the first palette so every screen follows the theme without edits. */
object Orbit {
    var mode by mutableStateOf("system")
    var sysDark by mutableStateOf(true)
    var desk by mutableStateOf(false)  // Desk mode is in front: always dark, whatever the rest of the app wears
    val dark get() = desk || mode == "dark" || (mode == "system" && sysDark)
    val look get() = if (dark) DARK else LIGHT

    private fun prefs(ctx: Context) = ctx.getSharedPreferences("orbit", Context.MODE_PRIVATE)

    fun load(ctx: Context) {
        mode = prefs(ctx).getString("mode", "system")!!.takeIf { it in MODES } ?: "system"
        Haptics.on = prefs(ctx).getBoolean("haptics", true)
        wash = prefs(ctx).getString("wash", "music")!!.takeIf { it in WASHES } ?: "music"
        sysDark = (ctx.resources.configuration.uiMode and android.content.res.Configuration.UI_MODE_NIGHT_MASK) ==
            android.content.res.Configuration.UI_MODE_NIGHT_YES
    }

    fun setMode(ctx: Context, m: String) { mode = m; prefs(ctx).edit { putString("mode", m) } }

    /** What colours Home's background: the music, the laptop's wallpaper, or nothing ("plain"). */
    var wash by mutableStateOf("music")
    fun setWash(ctx: Context, w: String) { wash = w; prefs(ctx).edit { putString("wash", w) } }

    val Indigo get() = look.accent        // filled accent (buttons, tracks, selected tab)
    val OnAccent get() = look.onAccent
    val Violet get() = look.accentInk     // accent used as text or icon tint
    val Cyan get() = look.accentInk
    val Navy get() = look.bg
    val Surface get() = look.card
    val SurfaceHigh get() = look.card2
    val Line get() = look.line
    val Text get() = look.ink
    val Dim get() = look.muted
    val Ok get() = look.ok
    val Bad get() = look.bad
    val Mono get() = look.mono
    val Radius get() = look.radius
    val Gradient: Brush get() = SolidColor(look.accent)
    val Hero: Brush get() = SolidColor(look.bg)
}

private fun typography(l: Look) = Typography(
    headlineMedium = TextStyle(fontFamily = l.sans, fontSize = 28.sp, fontWeight = FontWeight.W600, letterSpacing = (-0.6).sp),
    titleLarge = TextStyle(fontFamily = l.sans, fontSize = 20.sp, fontWeight = FontWeight.W600, letterSpacing = (-0.2).sp),
    titleMedium = TextStyle(fontFamily = l.sans, fontSize = 16.sp, fontWeight = FontWeight.W600),
    titleSmall = TextStyle(fontFamily = l.sans, fontSize = 14.sp, fontWeight = FontWeight.W600),
    bodyLarge = TextStyle(fontFamily = l.sans, fontSize = 16.sp),
    bodyMedium = TextStyle(fontFamily = l.sans, fontSize = 14.sp),
    bodySmall = TextStyle(fontFamily = l.sans, fontSize = 12.sp),
    labelLarge = TextStyle(fontFamily = l.sans, fontSize = 14.sp, fontWeight = FontWeight.W500),
    labelMedium = TextStyle(fontFamily = l.sans, fontSize = 12.sp, fontWeight = FontWeight.W500),
    labelSmall = TextStyle(fontFamily = l.sans, fontSize = 11.sp, fontWeight = FontWeight.W500),
)

@Composable
fun OrbitTheme(content: @Composable () -> Unit) {
    val sys = androidx.compose.foundation.isSystemInDarkTheme()
    androidx.compose.runtime.SideEffect { if (Orbit.sysDark != sys) Orbit.sysDark = sys }
    val l = Orbit.look
    val scheme = if (l.dark) darkColorScheme(
        primary = l.accent, onPrimary = l.onAccent, secondary = l.accentInk, tertiary = l.accentInk,
        background = l.bg, onBackground = l.ink, surface = l.bg, onSurface = l.ink,
        surfaceVariant = l.card, onSurfaceVariant = l.muted, surfaceContainer = l.card,
        surfaceContainerLow = l.card, surfaceContainerHigh = l.card2, surfaceContainerHighest = l.card2,
        secondaryContainer = l.accent, onSecondaryContainer = l.onAccent, outline = l.line, outlineVariant = l.line,
        error = l.bad,
    ) else lightColorScheme(
        primary = l.accent, onPrimary = l.onAccent, secondary = l.accentInk, tertiary = l.accentInk,
        background = l.bg, onBackground = l.ink, surface = l.bg, onSurface = l.ink,
        surfaceVariant = l.card, onSurfaceVariant = l.muted, surfaceContainer = l.card,
        surfaceContainerLow = l.card, surfaceContainerHigh = l.card2, surfaceContainerHighest = l.card2,
        secondaryContainer = l.accent, onSecondaryContainer = l.onAccent, outline = l.line, outlineVariant = l.line,
        error = l.bad,
    )
    MaterialTheme(colorScheme = scheme, typography = typography(l)) { Surface(color = l.bg, content = content) }
}

/** The one card style: flat surface, hairline edge, the theme's corner radius. */
@Composable
fun Card(modifier: Modifier = Modifier, brush: Brush? = null, content: @Composable BoxScope.() -> Unit) {
    val shape = RoundedCornerShape(Orbit.Radius)
    Box(
        modifier
            .clip(shape)
            .then(if (brush != null) Modifier.background(brush) else Modifier.background(Orbit.Surface))
            .border(1.dp, Orbit.Line, shape)
            .padding(16.dp),
        content = content,
    )
}

@Composable
fun BadgeIcon(icon: ImageVector, tint: Color = Orbit.Text, size: Dp = 40.dp) = Box(
    Modifier.size(size).clip(RoundedCornerShape(Orbit.Radius * .8f)).background(Orbit.SurfaceHigh),
    contentAlignment = Alignment.Center,
) { Icon(icon, null, tint = tint, modifier = Modifier.size(size * .5f)) }

/** Touch feedback that is really felt. Android's own (View.performHapticFeedback, what Compose calls) is silent when
 *  the phone's touch-vibration switch is off, and several of its newer kinds do nothing on some phones; so Orbit
 *  drives the vibrator itself, as media, and Settings → Vibrate on touch turns it off. */
object Haptics {
    var on by mutableStateOf(true)

    fun set(ctx: Context, v: Boolean) { on = v; ctx.getSharedPreferences("orbit", Context.MODE_PRIVATE).edit { putBoolean("haptics", v) } }

    /** The phone's own effect for each kind of touch (these have a fallback on phones without them). */
    internal fun effect(t: HapticFeedbackType): Int = when (t) {
        HapticFeedbackType.SegmentFrequentTick -> VibrationEffect.EFFECT_TICK
        HapticFeedbackType.LongPress, HapticFeedbackType.GestureThresholdActivate -> VibrationEffect.EFFECT_HEAVY_CLICK
        HapticFeedbackType.Reject -> VibrationEffect.EFFECT_DOUBLE_CLICK
        else -> VibrationEffect.EFFECT_CLICK
    }

    fun play(ctx: Context, t: HapticFeedbackType) {
        if (!on) return
        val v = ctx.getSystemService(Vibrator::class.java)?.takeIf { it.hasVibrator() } ?: return
        val e = VibrationEffect.createPredefined(effect(t))
        if (android.os.Build.VERSION.SDK_INT >= 33) v.vibrate(e, VibrationAttributes.createForUsage(VibrationAttributes.USAGE_MEDIA))
        else @Suppress("DEPRECATION") v.vibrate(e, AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_GAME).build())
    }
}

/** The one way screens vibrate: `rememberHaptic().performHapticFeedback(…)`, as Compose's own, but felt. */
@Composable
fun rememberHaptic(): HapticFeedback {
    val ctx = LocalContext.current.applicationContext
    return remember(ctx) {
        object : HapticFeedback {
            override fun performHapticFeedback(hapticFeedbackType: HapticFeedbackType) = Haptics.play(ctx, hapticFeedbackType)
        }
    }
}
