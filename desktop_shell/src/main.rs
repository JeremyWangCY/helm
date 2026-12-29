#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use serde_json::Value;
use tao::dpi::{LogicalSize, PhysicalPosition};
use tao::event::{Event, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoopBuilder};
use tao::window::{Icon as WindowIcon, WindowBuilder};
use tray_icon::menu::{Menu, MenuEvent, MenuItem};
use tray_icon::{Icon as TrayIconImg, MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use wry::http::{header::CONTENT_TYPE, Response, StatusCode};
use wry::WebViewBuilder;

const ICON_PNG: &[u8] = include_bytes!("../icons/icon.png");
const DEFAULT_PORTAL_FILENAME: &str = "工作导航台.html";
const PORTAL_ENTRY_URL: &str = "http://helm.localhost/index.html";

#[derive(Debug)]
enum UserEvent {
    DragWindow,
    MinimizeWindow,
    ToggleMaximize,
    HideToTray,
    ShowWindow,
    ReloadPortal,
    QuitApp,
    OpenExternal(String),
    TrashFile(String),
}

fn home_dir() -> Option<PathBuf> {
    std::env::var_os("USERPROFILE")
        .or_else(|| std::env::var_os("HOME"))
        .map(PathBuf::from)
}

fn config_path() -> Option<PathBuf> {
    if let Ok(env_p) = std::env::var("HELM_CONFIG") {
        let trimmed = env_p.trim();
        if !trimmed.is_empty() {
            return Some(PathBuf::from(trimmed));
        }
    }
    home_dir().map(|h| h.join(".helm").join("config.json"))
}

fn resolve_portal_html_path() -> Option<PathBuf> {
    if let Some(arg) = std::env::args().nth(1) {
        let p = PathBuf::from(arg.trim());
        if p.is_file() {
            return Some(p);
        }
    }
    let cfg_file = config_path()?;
    let raw = std::fs::read_to_string(&cfg_file).ok()?;
    let clean = raw.trim_start_matches('\u{feff}');
    let parsed: Value = serde_json::from_str(clean).ok()?;
    let root = parsed
        .get("workspace")
        .and_then(|w| w.get("root"))
        .and_then(|r| r.as_str())
        .map(|s| s.trim())
        .filter(|s| !s.is_empty())?;
    let filename = parsed
        .get("portal")
        .and_then(|p| p.get("filename"))
        .and_then(|f| f.as_str())
        .map(|s| s.trim())
        .filter(|s| !s.is_empty())
        .unwrap_or(DEFAULT_PORTAL_FILENAME);
    Some(PathBuf::from(root).join(filename))
}

fn percent_decode(input: &str) -> String {
    let bytes = input.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            let hex = &input[i + 1..i + 3];
            if let Ok(val) = u8::from_str_radix(hex, 16) {
                out.push(val);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn guess_mime(path: &Path) -> &'static str {
    match path
        .extension()
        .and_then(|e| e.to_str())
        .map(|s| s.to_ascii_lowercase())
        .as_deref()
    {
        Some("html") | Some("htm") => "text/html; charset=utf-8",
        Some("css") => "text/css; charset=utf-8",
        Some("js") | Some("mjs") => "application/javascript; charset=utf-8",
        Some("json") => "application/json; charset=utf-8",
        Some("svg") => "image/svg+xml",
        Some("png") => "image/png",
        Some("jpg") | Some("jpeg") => "image/jpeg",
        Some("webp") => "image/webp",
        Some("ico") => "image/x-icon",
        Some("pdf") => "application/pdf",
        Some("csv") => "text/csv; charset=utf-8",
        Some("md") | Some("txt") => "text/plain; charset=utf-8",
        _ => "application/octet-stream",
    }
}

fn resolve_custom_url_to_local_path(url: &str, portal_file: &Path) -> Option<PathBuf> {
    let stripped = url
        .strip_prefix("http://helm.localhost/")
        .or_else(|| url.strip_prefix("https://helm.localhost/"))
        .or_else(|| url.strip_prefix("helm://localhost/"))?;
    let clean_rel = stripped.split(['?', '#']).next().unwrap_or("");
    if clean_rel.is_empty() || clean_rel == "index.html" {
        return Some(portal_file.to_path_buf());
    }
    let decoded = percent_decode(clean_rel);
    let root = portal_file.parent()?;
    let mut candidate = root.to_path_buf();
    for seg in decoded.split('/') {
        if seg.is_empty() || seg == "." || seg == ".." {
            continue;
        }
        candidate.push(seg);
    }
    Some(candidate)
}

fn is_inline_viewable_url(url: &str) -> bool {
    let lower = url.to_ascii_lowercase();
    if lower == "about:blank" || lower.starts_with("data:") {
        return true;
    }
    if lower.starts_with("http://helm.localhost/")
        || lower.starts_with("https://helm.localhost/")
        || lower.starts_with("helm://localhost/")
    {
        let base = lower.split(['?', '#']).next().unwrap_or(&lower);
        return base.ends_with(".html") || base.ends_with(".htm") || base.ends_with('/');
    }
    false
}

fn open_with_system(target: &str) {
    let clean = target.trim();
    if clean.is_empty() {
        return;
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        let _ = Command::new("cmd")
            .args(["/C", "start", "", clean])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(CREATE_NO_WINDOW)
            .spawn();
    }
    #[cfg(target_os = "macos")]
    {
        let _ = Command::new("open").arg(clean).spawn();
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        let _ = Command::new("xdg-open").arg(clean).spawn();
    }
}

fn load_rgba_icon() -> Option<(Vec<u8>, u32, u32)> {
    let img = image::load_from_memory(ICON_PNG).ok()?.into_rgba8();
    let (w, h) = img.dimensions();
    Some((img.into_raw(), w, h))
}

fn fallback_missing_html(expected: Option<&Path>) -> String {
    let path_str = expected
        .map(|p| p.to_string_lossy().to_string())
        .unwrap_or_else(|| "~/.helm/config.json -> workspace.root".to_string());
    format!(
        r#"<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>领航台 · Helm</title>
<style>body{{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:#F8F9FC;color:#141B2D;font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;}}
.box{{max-width:520px;padding:24px 28px;border-radius:14px;background:#fff;border:1px solid #E3E8F2;box-shadow:0 4px 16px rgba(20,27,45,.06);}}
h1{{margin:0 0 8px;font-size:18px;}}p{{margin:6px 0;color:#4A556E;font-size:13px;line-height:1.6;}}
code{{background:#F2F5FA;padding:2px 6px;border-radius:5px;font-family:Consolas,monospace;font-size:12px;}}</style></head>
<body><div class="box"><h1>领航台 · Helm</h1><p>未找到离线工作导航台文件：</p><p><code>{}</code></p>
<p>请先在终端运行 <code>python -m helm.cli portal</code> 生成导航台，然后右键系统托盘选择「刷新导航台」。</p></div></body></html>"#,
        path_str
    )
}

#[cfg(windows)]
fn start_async_window_drag(window: &tao::window::Window) {
    use tao::platform::windows::WindowExtWindows;
    extern "system" {
        fn ReleaseCapture() -> i32;
        fn PostMessageW(hwnd: isize, msg: u32, wparam: usize, lparam: isize) -> i32;
    }
    const WM_SYSCOMMAND: u32 = 0x0112;
    const SC_MOVE_CAPTION: usize = 0xF012;
    let hwnd = window.hwnd();
    unsafe {
        ReleaseCapture();
        PostMessageW(hwnd, WM_SYSCOMMAND, SC_MOVE_CAPTION, 0);
    }
}

#[cfg(not(windows))]
fn start_async_window_drag(window: &tao::window::Window) {
    let _ = window.drag_window();
}

fn resolve_safe_workspace_child(rel: &str, portal_file: &Path) -> Option<PathBuf> {
    let trimmed = rel.trim().replace('\\', "/");
    if trimmed.is_empty() || trimmed.starts_with('/') || trimmed.contains(':') {
        return None;
    }
    let root = portal_file.parent()?.canonicalize().ok()?;
    let portal_canon = portal_file.canonicalize().ok();
    let mut candidate = root.clone();
    for seg in trimmed.split('/') {
        if seg.is_empty() || seg == "." || seg == ".." {
            return None;
        }
        candidate.push(seg);
    }
    let target = candidate.canonicalize().ok()?;
    if !target.is_file() || !target.starts_with(&root) {
        return None;
    }
    if let Some(ref pf) = portal_canon {
        if &target == pf {
            return None;
        }
    }
    Some(target)
}

#[cfg(windows)]
fn move_to_recycle_bin(path: &Path) -> bool {
    #[repr(C)]
    struct ShFileOpStructW {
        hwnd: isize,
        w_func: u32,
        p_from: *const u16,
        p_to: *const u16,
        f_flags: u16,
        f_any_operations_aborted: i32,
        h_name_mappings: isize,
        lpsz_progress_title: *const u16,
    }
    #[link(name = "shell32")]
    extern "system" {
        fn SHFileOperationW(lp_file_op: *mut ShFileOpStructW) -> i32;
    }
    const FO_DELETE: u32 = 3;
    const FOF_SILENT: u16 = 0x0004;
    const FOF_NOCONFIRMATION: u16 = 0x0010;
    const FOF_ALLOWUNDO: u16 = 0x0040;
    const FOF_NOERRORUI: u16 = 0x0400;

    // Strip extended-length prefix \\?\ because SHFileOperationW expects standard Win32 paths
    let raw = path.to_string_lossy();
    let clean = raw.strip_prefix(r"\\?\").unwrap_or(&raw);
    let mut wide: Vec<u16> = clean.encode_utf16().collect();
    wide.push(0);
    wide.push(0);

    let mut op = ShFileOpStructW {
        hwnd: 0,
        w_func: FO_DELETE,
        p_from: wide.as_ptr(),
        p_to: std::ptr::null(),
        f_flags: FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI,
        f_any_operations_aborted: 0,
        h_name_mappings: 0,
        lpsz_progress_title: std::ptr::null(),
    };
    let rc = unsafe { SHFileOperationW(&mut op as *mut ShFileOpStructW) };
    rc == 0 && op.f_any_operations_aborted == 0 && !path.exists()
}

#[cfg(not(windows))]
fn move_to_recycle_bin(_path: &Path) -> bool {
    false
}

fn main() -> wry::Result<()> {
    let portal_path = resolve_portal_html_path();
    let event_loop = EventLoopBuilder::<UserEvent>::with_user_event().build();
    let proxy = event_loop.create_proxy();

    let icon_data = load_rgba_icon();

    let mut wb = WindowBuilder::new()
        .with_title("领航台 · Helm")
        .with_decorations(false)
        .with_inner_size(LogicalSize::new(1280.0, 800.0))
        .with_min_inner_size(LogicalSize::new(960.0, 640.0));

    if let Some((ref rgba, w, h)) = icon_data {
        if let Ok(win_icon) = WindowIcon::from_rgba(rgba.clone(), w, h) {
            wb = wb.with_window_icon(Some(win_icon));
        }
    }

    let main_window = wb.build(&event_loop).expect("failed to create Helm desktop window");
    if let Some(monitor) = main_window.current_monitor() {
        let mon_pos = monitor.position();
        let mon_size = monitor.size();
        let win_size = main_window.outer_size();
        let x = mon_pos.x + ((mon_size.width as i32 - win_size.width as i32) / 2).max(0);
        let y = mon_pos.y + ((mon_size.height as i32 - win_size.height as i32) / 2).max(0);
        main_window.set_outer_position(PhysicalPosition::new(x, y));
    }
    let main_window_id = main_window.id();

    // System tray menu: Show / Reload / Quit
    let tray_menu = Menu::new();
    let item_show = MenuItem::new("显示主窗口", true, None);
    let item_reload = MenuItem::new("刷新导航台", true, None);
    let item_quit = MenuItem::new("退出", true, None);
    let _ = tray_menu.append(&item_show);
    let _ = tray_menu.append(&item_reload);
    let _ = tray_menu.append(&item_quit);

    let id_show = item_show.id().clone();
    let id_reload = item_reload.id().clone();
    let id_quit = item_quit.id().clone();

    let mut tray_builder = TrayIconBuilder::new()
        .with_menu(Box::new(tray_menu))
        .with_tooltip("领航台 · Helm");
    if let Some((ref rgba, w, h)) = icon_data {
        if let Ok(t_icon) = TrayIconImg::from_rgba(rgba.clone(), w, h) {
            tray_builder = tray_builder.with_icon(t_icon);
        }
    }
    let _tray_icon = tray_builder.build().ok();

    let proxy_menu = proxy.clone();
    MenuEvent::set_event_handler(Some(move |event: MenuEvent| {
        if event.id == id_show {
            let _ = proxy_menu.send_event(UserEvent::ShowWindow);
        } else if event.id == id_reload {
            let _ = proxy_menu.send_event(UserEvent::ReloadPortal);
        } else if event.id == id_quit {
            let _ = proxy_menu.send_event(UserEvent::QuitApp);
        }
    }));

    let proxy_tray = proxy.clone();
    TrayIconEvent::set_event_handler(Some(move |event: TrayIconEvent| {
        if let TrayIconEvent::Click {
            button: MouseButton::Left,
            button_state: MouseButtonState::Up,
            ..
        } = event
        {
            let _ = proxy_tray.send_event(UserEvent::ShowWindow);
        } else if let TrayIconEvent::DoubleClick {
            button: MouseButton::Left,
            ..
        } = event
        {
            let _ = proxy_tray.send_event(UserEvent::ShowWindow);
        }
    }));

    let proxy_ipc = proxy.clone();
    let proxy_nav = proxy.clone();
    let proxy_new = proxy.clone();

    let nav_portal = portal_path.clone();
    let new_portal = portal_path.clone();

    let main_webview = WebViewBuilder::new()
        .with_background_color((248, 249, 252, 255))
        .with_custom_protocol("helm".into(), move |_webview_id, request| {
            let req_path = request.uri().path();
            let current_portal = resolve_portal_html_path();
            let Some(portal_file) = current_portal else {
                return Response::builder()
                    .status(StatusCode::OK)
                    .header(CONTENT_TYPE, "text/html; charset=utf-8")
                    .body(fallback_missing_html(None).into_bytes().into())
                    .unwrap();
            };

            let target = if req_path == "/" || req_path == "/index.html" {
                portal_file.clone()
            } else {
                let decoded = percent_decode(req_path.trim_start_matches('/'));
                let mut p = portal_file.parent().unwrap_or(Path::new(".")).to_path_buf();
                for seg in decoded.split('/') {
                    if seg.is_empty() || seg == "." || seg == ".." {
                        continue;
                    }
                    p.push(seg);
                }
                p
            };

            match std::fs::read(&target) {
                Ok(bytes) => Response::builder()
                    .status(StatusCode::OK)
                    .header(CONTENT_TYPE, guess_mime(&target))
                    .body(bytes.into())
                    .unwrap(),
                Err(_) => Response::builder()
                    .status(StatusCode::OK)
                    .header(CONTENT_TYPE, "text/html; charset=utf-8")
                    .body(fallback_missing_html(Some(&target)).into_bytes().into())
                    .unwrap(),
            }
        })
        .with_url(PORTAL_ENTRY_URL)
        .with_initialization_script("window.__HELM_SHELL__ = true;")
        .with_navigation_handler(move |url| {
            if is_inline_viewable_url(&url) {
                return true;
            }
            let resolved = nav_portal
                .as_deref()
                .and_then(|pf| resolve_custom_url_to_local_path(&url, pf))
                .map(|p| p.to_string_lossy().to_string())
                .unwrap_or(url);
            let _ = proxy_nav.send_event(UserEvent::OpenExternal(resolved));
            false
        })
        .with_new_window_req_handler(move |url| {
            let resolved = new_portal
                .as_deref()
                .and_then(|pf| resolve_custom_url_to_local_path(&url, pf))
                .map(|p| p.to_string_lossy().to_string())
                .unwrap_or(url);
            let _ = proxy_new.send_event(UserEvent::OpenExternal(resolved));
            false
        })
        .with_ipc_handler(move |req| {
            let body = req.body().trim();
            if body == "win:drag" {
                let _ = proxy_ipc.send_event(UserEvent::DragWindow);
            } else if body == "win:minimize" {
                let _ = proxy_ipc.send_event(UserEvent::MinimizeWindow);
            } else if body == "win:maximize" {
                let _ = proxy_ipc.send_event(UserEvent::ToggleMaximize);
            } else if body == "win:close" {
                let _ = proxy_ipc.send_event(UserEvent::HideToTray);
            } else if body == "win:reload" {
                let _ = proxy_ipc.send_event(UserEvent::ReloadPortal);
            } else if let Some(ext) = body.strip_prefix("open:external:") {
                let _ = proxy_ipc.send_event(UserEvent::OpenExternal(ext.trim().to_string()));
            } else if let Some(rel) = body.strip_prefix("file:trash:") {
                let _ = proxy_ipc.send_event(UserEvent::TrashFile(rel.trim().to_string()));
            }
        })
        .build(&main_window)?;

    event_loop.run(move |event, _, control_flow| {
        *control_flow = ControlFlow::Wait;
        match event {
            Event::UserEvent(UserEvent::DragWindow) => {
                start_async_window_drag(&main_window);
            }
            Event::UserEvent(UserEvent::MinimizeWindow) => {
                main_window.set_minimized(true);
            }
            Event::UserEvent(UserEvent::ToggleMaximize) => {
                main_window.set_maximized(!main_window.is_maximized());
            }
            Event::UserEvent(UserEvent::HideToTray) => {
                main_window.set_visible(false);
            }
            Event::UserEvent(UserEvent::ShowWindow) => {
                main_window.set_visible(true);
                main_window.set_minimized(false);
                main_window.set_focus();
            }
            Event::UserEvent(UserEvent::ReloadPortal) => {
                let _ = main_webview.load_url(PORTAL_ENTRY_URL);
                main_window.set_visible(true);
                main_window.set_focus();
            }
            Event::UserEvent(UserEvent::OpenExternal(url)) => {
                open_with_system(&url);
            }
            Event::UserEvent(UserEvent::TrashFile(rel)) => {
                let ok = resolve_portal_html_path()
                    .and_then(|pf| resolve_safe_workspace_child(&rel, &pf))
                    .map(|target| move_to_recycle_bin(&target))
                    .unwrap_or(false);
                let rel_json = serde_json::to_string(&rel).unwrap_or_else(|_| "\"\"".to_string());
                let js = format!(
                    "window.__helmOnTrashResult && window.__helmOnTrashResult({}, {});",
                    if ok { "true" } else { "false" },
                    rel_json
                );
                let _ = main_webview.evaluate_script(&js);
            }
            Event::UserEvent(UserEvent::QuitApp) => {
                *control_flow = ControlFlow::Exit;
            }
            Event::WindowEvent {
                window_id,
                event: WindowEvent::CloseRequested,
                ..
            } => {
                if window_id == main_window_id {
                    main_window.set_visible(false);
                }
            }
            _ => {}
        }
    });
}
