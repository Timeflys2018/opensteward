//! OpenMuse 桌面壳：托管本地服务、托盘常驻、原生通知。
//!
//! 三件事刻意这样分工：
//! - **服务由壳托管**：用户双击图标就能用，不需要先开终端跑 `openmuse serve`。
//! - **窗口只是本地页面的容器**：所有业务仍在 Python 侧，壳不复制逻辑。
//! - **通知走原生通道**：网页关掉后，后台任务的结论由系统通知送出——这是浏览器
//!   推送做不到的那一半（Web 端只承诺"回到页面能看到"）。

use std::{process::Child, sync::Mutex};

use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Manager, WindowEvent,
};
use tauri_plugin_notification::NotificationExt;

/// 被壳托管的本地服务进程。退出时必须一起结束，否则会留下一个占用端口的孤儿。
struct Sidecar(Mutex<Option<Child>>);

#[tauri::command]
fn notify(app: tauri::AppHandle, title: String, body: String) -> Result<(), String> {
    app.notification()
        .builder()
        .title(title)
        .body(body)
        .show()
        .map_err(|err| err.to_string())
}

/// 窗口地址在 tauri.conf.json 里写死为同一个值，改这里要一起改。
const SERVE_ADDR: &str = "127.0.0.1:8000";

fn already_serving() -> bool {
    use std::net::{SocketAddr, TcpStream};
    use std::time::Duration;
    let Ok(addr) = SERVE_ADDR.parse::<SocketAddr>() else {
        return false;
    };
    TcpStream::connect_timeout(&addr, Duration::from_millis(300)).is_ok()
}

fn spawn_sidecar(app: &tauri::AppHandle) -> Option<Child> {
    if already_serving() {
        println!("本地服务已在 {SERVE_ADDR} 运行，壳不再重复启动");
        return None;
    }

    let binary = match std::env::var_os("OPENMUSE_SIDECAR") {
        Some(path) => std::path::PathBuf::from(path),
        None => match app.path().resource_dir() {
            Ok(base) => base.join("bin").join("openmuse"),
            Err(err) => {
                eprintln!("取不到资源目录：{err}");
                return None;
            }
        },
    };

    if !binary.exists() {
        // 开发形态下没有打包进来的 sidecar：让用户自己跑服务，壳照样能开窗口。
        eprintln!(
            "未找到 sidecar：{}。开发时请先运行 `openmuse serve`，或用 OPENMUSE_SIDECAR 指定路径",
            binary.display()
        );
        return None;
    }
    match std::process::Command::new(binary).arg("serve").spawn() {
        Ok(child) => Some(child),
        Err(err) => {
            eprintln!("启动本地服务失败：{err}");
            None
        }
    }
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_notification::init())
        .manage(Sidecar(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![notify])
        .setup(|app| {
            let child = spawn_sidecar(app.handle());
            *app.state::<Sidecar>().0.lock().unwrap() = child;

            let show = MenuItem::with_id(app, "show", "打开 OpenMuse", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &quit])?;

            TrayIconBuilder::new()
                .icon(app.default_window_icon().cloned().ok_or("缺少应用图标")?)
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => {
                        if let Some(window) = app.get_webview_window("main") {
                            let _ = window.show();
                            let _ = window.set_focus();
                        }
                    }
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        if let Some(window) = tray.app_handle().get_webview_window("main") {
                            let _ = window.show();
                            let _ = window.set_focus();
                        }
                    }
                })
                .build(app)?;

            Ok(())
        })
        .on_window_event(|window, event| {
            // 关窗不退出：后台任务还要跑，通知还要能弹。真正退出走托盘菜单。
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .build(tauri::generate_context!())
        .expect("OpenMuse 桌面壳构建失败")
        .run(|app, event| {
            // 退出时必须带走 sidecar，否则留下一个占用端口的孤儿服务进程。
            if let tauri::RunEvent::Exit = event {
                if let Some(mut child) = app.state::<Sidecar>().0.lock().unwrap().take() {
                    let _ = child.kill();
                }
            }
        });
}
