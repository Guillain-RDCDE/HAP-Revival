package org.haprevival.android.ui.components

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import org.haprevival.android.R
import org.haprevival.android.data.PlainError
import org.haprevival.android.ui.theme.Hap

/**
 * An error in one plain sentence, with the technical story folded away under
 * "Details" for whoever wants to report it.
 */
@Composable
fun ErrorText(
    error: PlainError,
    modifier: Modifier = Modifier,
    color: Color = Hap.Muted,
    style: TextStyle = MaterialTheme.typography.bodyMedium,
) {
    var open by rememberSaveable(error.details) { mutableStateOf(false) }
    Column(modifier) {
        Text(stringResource(error.res, *error.args.toTypedArray()), style = style, color = color)
        val details = error.details
        if (!details.isNullOrBlank()) {
            Text(
                stringResource(if (open) R.string.error_hide_details else R.string.error_details),
                color = Hap.Gold, style = MaterialTheme.typography.labelMedium,
                modifier = Modifier.padding(top = 6.dp).pressable({ open = !open }, haptic = null),
            )
            AnimatedVisibility(open) {
                Text(
                    details, color = Hap.Faint, fontFamily = FontFamily.Monospace,
                    style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 4.dp),
                )
            }
        }
    }
}
