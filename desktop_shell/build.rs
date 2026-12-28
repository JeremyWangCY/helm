fn main() {
    println!("cargo:rerun-if-changed=icons/icon.ico");
    #[cfg(windows)]
    {
        let mut res = winres::WindowsResource::new();
        res.set_icon("icons/icon.ico");
        res.set("ProductName", "领航台 · Helm");
        res.set("FileDescription", "领航台 · Helm — 轻量离线个人工作中枢");
        res.set("LegalCopyright", "Helm");
        res.compile().expect("failed to compile Windows icon resource");
        if let Ok(out_dir) = std::env::var("OUT_DIR") {
            let obj = std::path::Path::new(&out_dir).join("resource.o");
            if obj.exists() {
                println!("cargo:rustc-link-arg={}", obj.display());
            }
        }
    }
}
