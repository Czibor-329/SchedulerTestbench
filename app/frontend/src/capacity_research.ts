/** 产能研究独立页面：切换三篇研究并连接现有计算与设备接口。 */
import {requestJson, requestLoadlockCapacityStudy} from "./api_client";
import {createLoadlockCapacityStudy, type StudyResult} from "./loadlock_capacity_study";
import {initializeVacuumCapacityStudy} from "./vacuum_capacity_study";
import {initializeVacuumCleaningStudy} from "./vacuum_cleaning_study";
const theory = document.getElementById("theoryCapacityView") as HTMLElement;
const vacuum = document.getElementById("vacuumCapacityView") as HTMLElement;
const cleaning = document.getElementById("vacuumCleaningView") as HTMLElement;
const views: Record<string, HTMLElement> = {"theory-capacity": theory, "vacuum-capacity": vacuum, "vacuum-cleaning": cleaning};
createLoadlockCapacityStudy({root: theory, listDevices: async () => {
  const response = await requestJson("/api/workspaces");
  return (response.devices || []).map((device: {id: string; name: string}) => ({id: String(device.id), name: String(device.name || "未命名设备")}));
}, requestStudy: async deviceId => await requestLoadlockCapacityStudy(deviceId) as StudyResult}).initialize();
document.querySelectorAll<HTMLButtonElement>("[data-study]").forEach(button => {
  button.addEventListener("click", () => {
    const name = button.dataset.study || "";
    if (!views[name]) return;
    for (const [key, view] of Object.entries(views)) view.classList.toggle("active", key === name);
    document.querySelectorAll<HTMLButtonElement>("[data-study]").forEach(item => item.setAttribute("aria-pressed", String(item === button)));
    if (name === "vacuum-capacity") initializeVacuumCapacityStudy(vacuum);
    if (name === "vacuum-cleaning") initializeVacuumCleaningStudy(cleaning);
    window.scrollTo(0, 0);
  });
});
