/** 更新按钮只在启动检查发现上游提交时显示。 */
export function initializeApplicationUpdate(): void {
  const button = document.getElementById("applicationUpdateButton") as HTMLButtonElement | null;
  if (!button) return;
  let instance = "";
  /** 等待后台检查，不阻塞页面加载。 */
  async function check(): Promise<void> {
    try {
      const status = await (await fetch("/api/update-status", {cache: "no-store"})).json();
      instance = status.instance;
      if (status.checking) { window.setTimeout(check, 1000); return; }
      button!.hidden = !status.available;
    } catch { button!.hidden = true; }
  }
  button.addEventListener("click", async () => {
    button.disabled = true;
    button.textContent = "正在更新…";
    try {
      const response = await fetch("/api/update", {method: "POST"});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "更新失败");
      button.textContent = "正在重启…";
      const poll = async (): Promise<void> => {
        try {
          const status = await (await fetch("/api/update-status", {cache: "no-store"})).json();
          if (status.instance && status.instance !== instance) { window.location.reload(); return; }
        } catch { /* 服务重启期间继续等待。 */ }
        window.setTimeout(poll, 1000);
      };
      window.setTimeout(poll, 1000);
    } catch (error) {
      window.alert(error instanceof Error ? error.message : "更新失败");
      button.disabled = false;
      button.textContent = "发现更新";
    }
  });
  void check();
}
