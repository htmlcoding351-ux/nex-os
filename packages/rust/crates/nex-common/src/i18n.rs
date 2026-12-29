//! Interface language: Indonesian when the session asks for it, English otherwise.
use std::sync::OnceLock;

/// Decide from the usual variables, in the order gettext uses.
fn indonesian(language: Option<&str>, others: [Option<&str>; 3]) -> bool {
    let locale = others.into_iter().flatten().find(|v| !v.is_empty()).unwrap_or("");
    // gettext ignores LANGUAGE in the C locale, so that scripts get stable text.
    if locale.is_empty() || matches!(locale.split('.').next(), Some("C" | "POSIX")) {
        return false;
    }
    let first = language.and_then(|l| l.split(':').find(|p| !p.is_empty())).unwrap_or(locale);
    first == "id" || first.starts_with("id_") || first.starts_with("id.")
}

pub fn is_indonesian() -> bool {
    static ID: OnceLock<bool> = OnceLock::new();
    *ID.get_or_init(|| {
        let v = |k| std::env::var(k).ok();
        let (a, b, c, d) = (v("LANGUAGE"), v("LC_ALL"), v("LC_MESSAGES"), v("LANG"));
        indonesian(a.as_deref(), [b.as_deref(), c.as_deref(), d.as_deref()])
    })
}

/// Pick the text for the current language.
pub fn tr<'a>(en: &'a str, id: &'a str) -> &'a str {
    if is_indonesian() { id } else { en }
}

#[cfg(test)]
mod tests {
    use super::indonesian;

    #[test]
    fn follows_gettext_rules() {
        assert!(indonesian(None, [None, None, Some("id_ID.UTF-8")]));
        assert!(indonesian(Some("id:en"), [None, None, Some("en_US.UTF-8")]));
        assert!(!indonesian(Some("en"), [None, None, Some("id_ID.UTF-8")]));
        assert!(!indonesian(Some("id"), [Some("C.UTF-8"), None, Some("id_ID.UTF-8")]));
        assert!(!indonesian(None, [None, None, None]));
        assert!(!indonesian(None, [None, None, Some("ig_NG")]));
    }
}
