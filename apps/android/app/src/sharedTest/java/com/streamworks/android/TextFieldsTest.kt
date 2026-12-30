package com.streamworks.android

import android.content.ClipData
import android.content.ClipboardManager
import androidx.activity.ComponentActivity
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.setTextAndPlaceCursorAtEnd
import androidx.compose.runtime.*
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.StateRestorationTester
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.text.TextRange
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.streamworks.android.catalog.CatalogSnapshot
import com.streamworks.android.ui.*
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class TextFieldsTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private fun SemanticsNodeInteraction.paste(text: String) {
        performSemanticsAction(SemanticsActions.RequestFocus)
        compose.runOnIdle {
            compose.activity.getSystemService(ClipboardManager::class.java)!!
                .setPrimaryClip(ClipData.newPlainText("teste", text))
        }
        performSemanticsAction(SemanticsActions.PasteText)
        compose.waitForIdle()
    }

    @Test fun searchEditsReachViewModelAndExternalChangesDoNotEcho() {
        val vm = compose.runOnUiThread {
            CatalogViewModel(compose.activity.application, CatalogSnapshot(1, 1, 0, emptyList(), emptyMap(), emptyMap()))
        }
        val edits = mutableListOf<String>()
        var submitted: String? = null
        compose.setContent {
            StreamworksTheme {
                SearchBar(vm.query.collectAsState().value, { edits.add(it); vm.setQuery(it) }, { submitted = vm.query.value }, {})
            }
        }
        val field = compose.onNode(hasSetTextAction())
        field.performTextInput("ac")
        field.performTextInputSelection(TextRange(1))
        field.performTextInput("b")
        compose.runOnIdle { assertEquals("abc", vm.query.value) }
        field.assert(SemanticsMatcher.expectValue(SemanticsProperties.TextSelectionRange, TextRange(2)))
        compose.runOnIdle { vm.setQuery("voz") }
        field.assertTextContains("voz").assertIsFocused()
        assertEquals(listOf("ac", "abc"), edits)
        compose.onNodeWithContentDescription("Limpar").performClick()
        field.assertTextContains("")
        field.paste("canal\nlocal")
        field.performImeAction()
        field.assertIsNotFocused()
        assertEquals("canal local", submitted)
        compose.runOnIdle { vm.setQuery("") }
        field.assertTextContains("")
    }

    @Test fun bothDoneActionsUseCurrentAddressAndMaskedCode() {
        var url by mutableStateOf("https://a.invalid")
        val saves = mutableListOf<Triple<String, Boolean, String>>()
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.PHONE) {
                    ControlRoomPanel(url, false, null, { address, http, code -> saves.add(Triple(address, http, code)) }, { url = "" }, true)
                }
            }
        }
        val fields = compose.onAllNodes(hasSetTextAction())
        val address = fields[0]
        val code = fields[1]
        address.assertTextContains(url)
        address.performTextClearance()
        address.performTextInput("rascunho")
        compose.runOnIdle { url = "http://b.invalid" }
        address.assertTextContains(url)
        address.performTextClearance()
        address.paste("http://c.invalid")
        code.assert(SemanticsMatcher.keyIsDefined(SemanticsProperties.Password))
        code.performTextInput("teste")
        code.performTextClearance()
        code.paste("Ab9")
        code.performImeAction()
        address.performSemanticsAction(SemanticsActions.RequestFocus).performImeAction()
        assertEquals(List(2) { Triple("http://c.invalid", true, "Ab9") }, saves)
        compose.onNodeWithText("Usar sem servidor").performClick()
        address.assertTextContains("")
    }

    @Test fun savedStateRestoresAddressButNeverThePairingCode() {
        val restoration = StateRestorationTester(compose)
        var saved: Pair<String, String>? = null
        restoration.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.PHONE) {
                    ControlRoomPanel("", false, null, { address, _, code -> saved = address to code }, {}, true)
                }
            }
        }
        val fields = compose.onAllNodes(hasSetTextAction())
        fields[0].performTextInput("https://local.invalid")
        fields[1].performTextInput("temporario")
        restoration.emulateSavedInstanceStateRestore()
        fields[0].assertTextContains("https://local.invalid")
        fields[0].performSemanticsAction(SemanticsActions.RequestFocus).performImeAction()
        assertEquals("https://local.invalid" to "", saved)
    }

    @Test fun undoAndLateEchoesKeepTheQueryEqualToTheText() {
        var query by mutableStateOf("")
        val edits = mutableListOf<String>()
        lateinit var state: TextFieldState
        compose.setContent { state = rememberQueryField(query) { edits.add(it) } }
        compose.runOnIdle { state.setTextAndPlaceCursorAtEnd("a") }
        compose.runOnIdle { state.setTextAndPlaceCursorAtEnd("ab") }
        // O dono devolve "a" depois de "ab" já estar na tela.
        compose.runOnIdle { query = "a" }
        compose.runOnIdle { assertEquals("ab", state.text.toString()) }
        compose.runOnIdle { query = "ab" }
        compose.runOnIdle { state.edit { append("c") } }
        compose.runOnIdle { query = "abc" }
        compose.runOnIdle { state.undoState.undo() }
        compose.runOnIdle { assertEquals(state.text.toString(), edits.last()) }
        compose.runOnIdle { query = edits.last() }
        // Limpar por fora ainda vale, mesmo voltando a um valor já digitado.
        compose.runOnIdle { query = "" }
        compose.runOnIdle { assertEquals("", state.text.toString()) }
    }

    @Test fun disconnectingOrClosingTheFormForgetsTheCode() {
        var url by mutableStateOf("https://a.invalid")
        val codes = mutableListOf<String>()
        compose.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.PHONE) {
                    ControlRoomPanel(url, false, null, { _, _, code -> codes.add(code) }, { url = "" }, true)
                }
            }
        }
        val code = compose.onAllNodes(hasSetTextAction())[1]
        code.performTextInput("segredo")
        val semantics = code.fetchSemanticsNode().config
        assertEquals("•".repeat(7), semantics[SemanticsProperties.EditableText].text)
        assertEquals(emptyList<Any?>(), semantics.map { it.value }.filter { "segredo" in it.toString() })
        compose.onNodeWithText("Usar sem servidor").performClick()
        compose.onNodeWithText("Conectar").performClick()
        assertEquals(listOf(""), codes)
    }

    @Test fun restoringWithAnotherServerDropsTheOldCleartextPermission() {
        val restoration = StateRestorationTester(compose)
        var url = "http://a.invalid"
        var allowed: Boolean? = null
        restoration.setContent {
            StreamworksTheme {
                CompositionLocalProvider(LocalFormFactor provides FormFactor.PHONE) {
                    ControlRoomPanel(url, false, null, { _, http, _ -> allowed = http }, {}, true)
                }
            }
        }
        url = "https://b.invalid"
        restoration.emulateSavedInstanceStateRestore()
        compose.onNodeWithText("Conectar").performClick()
        assertEquals(false, allowed)
    }
}
