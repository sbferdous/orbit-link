fn main() {
    if std::env::var_os("CARGO_FEATURE_UI").is_some() {
        let cfg = slint_build::CompilerConfiguration::new().with_style("fluent".into()); // Windows 11 look
        slint_build::compile_with_config("ui/app.slint", cfg).expect("ui/app.slint");
    }
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        let mut res = winresource::WindowsResource::new();
        res.set_icon("assets/app.ico").set("FileDescription", "Orbit Link").set("ProductName", "Orbit Link");
        res.compile().expect("Windows resources (icon)");
    }
}
