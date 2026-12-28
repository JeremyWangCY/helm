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
use wry::WebViewBuilder;

const ICON_PNG: &[u8] = include_bytes!("../icons/icon.png");
const DEFAULT_PORTAL_FILENAME: &str = "工作导航台.html";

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

fn path_to_file_url(path: &Path) -> String {
    let norm = path.to_string_lossy().replace('\\', "/");
    let stripped = norm.strip_prefix("//?/").unwrap_or(&norm);
    let mut out = String::from("file:///");
    for ch in stripped.chars() {
        match ch {
            ' ' => out.push_str("%20"),
            '#' => out.push_str("%23"),
            '?' => out.push_str("%3F"),
            '%' => out.push_str("%25"),
            '[' => out.push_str("%5B"),
            ']' => out.push_str("%5D"),
            _ => out.push(ch),
        }
    }
    out
}

fn is_inline_html_url(url: &str) -> bool {
    let lower = url.to_ascii_lowercase();
    if !lower.starts_with("file://") {
        return false;
    }
    let base = lower.split(['?', '#']).next().unwrap_or(&lower);
    base.ends_with(".html") || base.ends_with(".htm")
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

fn main() -> wry::Result<()> {
    let portal_path = resolve_portal_html_path();
    let initial_url = portal_path
        .as_deref()
        .filter(|p| p.is_file())
        .map(path_to_file_url);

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

    let mut wvb = WebViewBuilder::new()
        .with_background_color((248, 249, 252, 255))
        .with_initialization_script("window.__HELM_SHELL__ = true;")
        .with_navigation_handler(move |url| {
            if is_inline_html_url(&url) || url == "about:blank" || url.starts_with("data:") {
                return true;
            }
            let _ = proxy_nav.send_event(UserEvent::OpenExternal(url));
            false
        })
        .with_new_window_req_handler(move |url| {
            let _ = proxy_new.send_event(UserEvent::OpenExternal(url));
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
            }
        });

    wvb = if let Some(ref url) = initial_url {
        wvb.with_url(url)
    } else {
        wvb.with_html(fallback_missing_html(portal_path.as_deref()))
    };

    let main_webview = wvb.build(&main_window)?;

    event_loop.run(move |event, _, control_flow| {
        *control_flow = ControlFlow::Wait;
        match event {
            Event::UserEvent(UserEvent::DragWindow) => {
                let _ = main_window.drag_window();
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
                if let Some(p) = resolve_portal_html_path() {
                    if p.is_file() {
                        let _ = main_webview.load_url(&path_to_file_url(&p));
                        main_window.set_visible(true);
                        main_window.set_focus();
                        return;
                    }
                }
                let _ = main_webview.evaluate_script("window.location.reload();");
            }
            Event::UserEvent(UserEvent::OpenExternal(url)) => {
                open_with_system(&url);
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
