.pragma library

// Helpers for showing fields and text, used by the bar panel and the options card.
//
// Not in Shared.js on purpose: the running service keeps that file loaded across
// a plugin update, so a newer Panel.qml may still get the older Shared.js.

// --- enum controls ----------------------------------------------------------

// The one rule for how a choice is shown, in the bar panel and in the options
// card: chips up to this many choices, a "‹ value ›" stepper beyond it. Both
// places wrap chips onto more lines, so six fit the narrower card too.
var maxChips = 6

function usesChips(field) {
  return !!field && field.type === "enum" && (field.choices || []).length <= maxChips
}

// --- text -------------------------------------------------------------------

// Puts values[0] in place of %1, values[1] of %2, and so on, in one go. For
// strings with more than one hole, where chained .arg() calls go wrong: a plural
// form may leave out %1 ("one file → %2"), and a file name may hold a "%2".
function fill(text, values) {
  return String(text).replace(/%([1-9])/g, function(hole, n) {
    return n <= values.length ? String(values[n - 1]) : hole
  })
}

// The path in a file:// URI. One with a stray "%" was never encoded: keep it as it is.
function decodePath(text) {
  try { return decodeURIComponent(text) } catch (e) { return text }
}

// --- text from the backend ----------------------------------------------------

// `peel` and `peel-tool` answer in English. Each label has a catalog key made
// from its id (i18n/en.json lists them); the backend's own text is the fallback,
// so a field or choice the catalogs do not know yet still reads properly.
// `strings` is the caller's Commons.Translations: call these inside bindings.

function fieldLabel(strings, field) {
  return strings.t("field." + field.key, String(field.label || field.key))
}

function fieldDescription(strings, field) {
  return strings.t("field." + field.key + ".description", String(field.description || ""))
}

function fieldPlaceholder(strings, field) {
  return strings.t("field." + field.key + ".placeholder", String(field.placeholder || ""))
}

function choiceLabel(strings, field, choice) {
  return strings.t("field." + field.key + ".choice." + choice.value, String(choice.label))
}
