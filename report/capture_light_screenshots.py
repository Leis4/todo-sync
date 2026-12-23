"""Capture actual PySide6 client states against a temporary running HTTP server.
No production database is touched. Light theme and larger text are for the report.
The title strips are editorial; the widgets and data are from the actual program.
"""
import io
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = "2"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont
import requests
from PySide6.QtCore import QBuffer, QIODevice, QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QTabWidget, QInputDialog, QFileDialog, QMessageBox
from client import Window

OUT = ROOT / "report" / "figures" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
URL = "http://127.0.0.1:8000"
TITLES = [
    "Проверить состояние посевов",
    "Заказать удобрения на склад",
    "Составить график полива",
    "Осмотреть трактор перед выходом",
    "Подготовить отчёт по надоям",
]
NEW_TITLE = "Проверить всходы поля №3"
FONT = subprocess.check_output(["fc-match", "-f", "%{file}", "PT Sans"], text=True).strip()

def image_of(widget):
    app.processEvents()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert widget.grab().save(buffer, "PNG")
    return Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGB")

def title_strip(im, title):
    h = max(36, round(im.width * .035))
    out = Image.new("RGB", (im.width, im.height+h), "#e8edf2")
    out.paste(im, (0, h))
    draw = ImageDraw.Draw(out)
    font = ImageFont.truetype(FONT, max(18, round(h*.52)))
    draw.text((h*.45, h*.20), title, font=font, fill="#233344")
    draw.line((0,h-1,im.width,h-1),fill="#a9b5c2",width=2)
    draw.rectangle((0,0,out.width-1,out.height-1), outline="#b5c0ca", width=2)
    return out

def snapshot(window):
    return title_strip(image_of(window), window.windowTitle())

def compact(im, top_fraction, bottom_fraction=.09):
    """Remove only unoccupied middle area of the stats/about pages."""
    top = int(im.height*top_fraction)
    bottom = int(im.height*(1-bottom_fraction))
    if top >= bottom:
        return im
    result = Image.new("RGB", (im.width,top+im.height-bottom), "white")
    result.paste(im.crop((0,0,im.width,top)),(0,0))
    result.paste(im.crop((0,bottom,im.width,im.height)),(0,top))
    return result

def make_window():
    w=Window(URL)
    w.setStyleSheet(w.styleSheet().replace("12px 'Segoe UI'", "17px 'PT Sans'").replace("11px", "14px").replace("22px", "26px") + "\nQDialog, QInputDialog { background: white; color:#26384b; }")
    w.resize(900,660)
    w.show()
    w.refresh()
    assert len(w.tasks)==5
    w.list.setCurrentRow(0)
    app.processEvents()
    return w

app=QApplication([])
app.setStyle("Fusion")
palette=QPalette()
for role,color in [
    (QPalette.ColorRole.Window,"#f4f7fa"),(QPalette.ColorRole.WindowText,"#26384b"),
    (QPalette.ColorRole.Base,"#ffffff"),(QPalette.ColorRole.AlternateBase,"#f4f7fa"),
    (QPalette.ColorRole.Text,"#26384b"),(QPalette.ColorRole.Button,"#f0f4f7"),
    (QPalette.ColorRole.ButtonText,"#26384b"),(QPalette.ColorRole.Highlight,"#e1f3e8"),
    (QPalette.ColorRole.HighlightedText,"#175336"),(QPalette.ColorRole.PlaceholderText,"#637487")]:
    palette.setColor(role,QColor(color))
app.setPalette(palette)

with tempfile.TemporaryDirectory() as temp:
    env=dict(os.environ,TODO_DB=str(Path(temp)/"capture.sqlite"))
    with open(Path(temp)/"server.log","w+") as log:
        proc=subprocess.Popen([sys.executable,"-m","uvicorn","server:app","--host","127.0.0.1","--port","8000"],cwd=ROOT,env=env,stdout=log,stderr=log)
        try:
            for _ in range(100):
                try:
                    r=requests.get(URL+"/tasks",timeout=.4)
                    if r.ok: break
                except requests.RequestException:
                    pass
                time.sleep(.1)
            else:
                log.seek(0)
                raise RuntimeError("Server did not start: "+log.read())
            for title in reversed(TITLES):
                requests.post(URL+"/tasks",json={"title":title},timeout=3).raise_for_status()
            rows=requests.get(URL+"/tasks",timeout=3).json()
            for row in rows[-2:]:
                requests.patch(URL+"/tasks/"+str(row["id"]),timeout=3).raise_for_status()
            w=make_window()
            background=snapshot(w)
            background.save(OUT/"tasks.png",optimize=True)

            captured=[]
            def edit_modal():
                d=app.activeModalWidget()
                if not isinstance(d,QInputDialog):
                    d=next((x for x in app.topLevelWidgets() if isinstance(x,QInputDialog) and x.isVisible()),None)
                if d is None:
                    QTimer.singleShot(40,edit_modal)
                    return
                try:
                    d.setTextValue(NEW_TITLE)
                    d.resize(390,150)
                    app.processEvents()
                    modal=title_strip(image_of(d),d.windowTitle())
                    scene=background.copy()
                    x=(scene.width-modal.width)//2
                    y=(scene.height-modal.height)//2
                    scene.paste(modal,(x,y))
                    scene.save(OUT/"edit.png",optimize=True)
                    captured.append(True)
                    d.accept()
                except Exception:
                    d.reject()
                    raise
            QTimer.singleShot(80,edit_modal)
            def reject_if_stuck():
                d=app.activeModalWidget()
                if isinstance(d,QInputDialog): d.reject()
            QTimer.singleShot(4000,reject_if_stuck)
            w.edit_task()
            assert captured and w.tasks[0]["title"]==NEW_TITLE
            tabs=w.findChild(QTabWidget)
            tabs.setCurrentIndex(1)
            app.processEvents()
            assert w.total_value.text()=="5" and w.open_value.text()=="3" and w.done_value.text()=="2" and w.progress.value()==40
            compact(snapshot(w),.71).save(OUT/"stats.png",optimize=True)
            tabs.setCurrentIndex(2)
            app.processEvents()
            compact(snapshot(w),.45).save(OUT/"about.png",optimize=True)
            tabs.setCurrentIndex(0)
            w.list.setCurrentRow(0)
            second=make_window()
            assert w.tasks==second.tasks and second.tasks[0]["title"]==NEW_TITLE
            a,b=snapshot(w),snapshot(second)
            gap=max(16,a.width//65)
            both=Image.new("RGB",(max(a.width,b.width),a.height+b.height+gap),"white")
            both.paste(a,(0,0));both.paste(b,(0,a.height+gap))
            both.save(OUT/"two_clients.png",optimize=True)
            # Exercise the actual export, then retain the authentic Windows Notepad
            # capture from the project, whose text matches the exported task list.
            export=Path(temp)/"tasks.txt"
            original_dialog=QFileDialog.getSaveFileName
            original_message=QMessageBox.information
            try:
                QFileDialog.getSaveFileName=staticmethod(lambda *a,**k:(str(export),"TXT (*.txt)"))
                QMessageBox.information=staticmethod(lambda *a,**k:QMessageBox.StandardButton.Ok)
                w.save_txt()
            finally:
                QFileDialog.getSaveFileName=original_dialog
                QMessageBox.information=original_message
            expected=["[ ] "+NEW_TITLE]+["[ ] "+t for t in TITLES[1:3]]+["[x] "+t for t in TITLES[3:]]
            assert export.read_text(encoding="utf-8-sig").splitlines()==expected
            # Existing export screenshot is already light; enlarge its relevant
            # content without redrawing or changing the five text lines.
            txt=Image.open(OUT/"export_txt.png").convert("RGB")
            txt=txt.crop((0,0,txt.width,min(txt.height,180)))
            txt.resize((txt.width*2,txt.height*2),Image.Resampling.LANCZOS).save(OUT/"export_txt.png",optimize=True)
            second.close();w.close()
            (OUT/".light-captures-v1").write_text("Captured actual Qt widgets against temporary HTTP server; edited title strips and composition for print.\n",encoding="utf-8")
            print("Captured six report illustrations; real rename, shared list, statistics and export verified.")
        finally:
            proc.terminate()
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired: proc.kill();proc.wait()
