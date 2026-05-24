"""Minimal NiceGUI hello-world: renders a single playing card.

Run:  uv run python ui/hello.py
Open: http://localhost:8080
"""

from nicegui import ui


@ui.page("/")
def index() -> None:
    with ui.column().classes("w-full items-center mt-16 gap-6"):
        ui.label("Snow Game · 工程骨架 hello").classes("text-2xl font-semibold")
        ui.label("Phase 0 Day 4-5:NiceGUI 能渲染一张牌").classes("text-sm text-gray-500")
        with ui.card().classes(
            "w-40 h-60 bg-blue-50 border-2 border-blue-400 "
            "rounded-xl shadow-lg flex flex-col justify-between p-3"
        ):
            ui.label("7").classes("text-2xl font-bold text-blue-700 self-start")
            ui.label("7").classes("text-7xl font-bold text-blue-600 self-center")
            ui.label("7").classes("text-2xl font-bold text-blue-700 self-end rotate-180")


if __name__ in {"__main__", "__mp_main__"}:
    ui.run(title="Snow Game", port=8080, reload=False, show=True)
