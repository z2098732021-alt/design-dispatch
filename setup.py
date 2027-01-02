"""Local, project-scoped installer. No account, registry, or global agent edits."""
import argparse, hashlib, json, os, platform, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
NAME="design-dispatch"
PROFILES={"codex":".agents/skills","claude":".claude/skills","gemini":".gemini/skills","generic":".design-dispatch/skills"}
def need(ok,reason):
    if not ok:raise SystemExit(reason)
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def standard_venv_link(root,f,platform_name=None):
    if platform_name is None:platform_name=os.name
    lib=root/"lib"
    return (platform_name!="nt" and f==root/"lib64" and os.readlink(f)=="lib" and
            lib.is_dir() and not lib.is_symlink() and not getattr(lib,"is_junction",lambda:False)())
def files(root,allow_venv_lib64=False):
    need(not root.is_symlink() and not getattr(root,"is_junction",lambda:False)(),
         "Unexpected root "+str(root))
    paths={}
    for f in sorted(root.rglob("*")):
        if f.is_symlink():
            # POSIX venv --copies may create lib64 -> lib.
            need(allow_venv_lib64 and standard_venv_link(root,f),"Unexpected link "+str(f))
            continue
        need(not getattr(f,"is_junction",lambda:False)(),"Unexpected link "+str(f))
        if f.is_file() and "__pycache__" not in f.parts:paths[f.relative_to(root).as_posix()]=sha(f)
    return paths
def verify():
    data=json.loads((HERE/"manifest.json").read_text(encoding="utf8"))
    for rel,expected in data["files"].items():
        f=HERE/rel
        need(f.resolve().is_relative_to(HERE) and f.is_file() and sha(f)==expected,"Missing or changed: "+rel)
    for part in (NAME,"runtime","wheels"):
        expected={n[len(part)+1:]:h for n,h in data["files"].items() if n.startswith(part+"/")}
        need(files(HERE/part)==expected,"Unexpected files: "+part)
    return data
def run(*args):
    p=subprocess.run([str(i) for i in args],capture_output=True,encoding="utf8",errors="replace")
    need(p.returncode==0,"Step failed: "+str(args[1:3])+"\n"+(p.stdout+p.stderr)[-2200:])
    return p.stdout
def relative(root,p):
    return os.path.relpath(p,root).replace(os.sep,"/")
def program(name):
    result=shutil.which(name)
    if result:return result
    if os.name=="nt":
        dirs=[Path(os.environ.get("ProgramFiles","C:/Program Files")),Path.home()/"AppData"/"Local"]
        patterns={"acad":"Autodesk/AutoCAD */acad.exe","SketchUp":"SketchUp/SketchUp */SketchUp.exe","blender":"Blender Foundation/Blender */blender.exe","officecli":"OfficeCLI/officecli.exe","accoreconsole":"Autodesk/AutoCAD */accoreconsole.exe","SketchUpAPI.dll":"SketchUp/SketchUp */SketchUp/SketchUpAPI.dll"}
        if name in patterns:
            for d in dirs:
                hits=sorted(d.glob(patterns[name]))
                if hits:return str(hits[-1])
    if name=="blender" and os.name=="nt":
        import winreg
        for hive in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive,r"Software\Microsoft\Windows\CurrentVersion\Uninstall") as key:
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            with winreg.OpenKey(key,winreg.EnumKey(key,i)) as entry:
                                if winreg.QueryValueEx(entry,"DisplayName")[0].startswith("Blender"):
                                    binary=Path(winreg.QueryValueEx(entry,"InstallLocation")[0])/"blender.exe"
                                    if binary.is_file():return str(binary)
                        except OSError:pass
            except OSError:pass
    return None
def select(agent,root):
    if agent!="auto":return agent
    for key,name in (("CLAUDECODE","claude"),("GEMINI_CLI","gemini"),("CODEX_THREAD_ID","codex"),("CODEX_HOME","codex")):
        if os.environ.get(key):return name
    choices=[name for name,folder in PROFILES.items() if name!="generic" and (root/folder.split("/")[0]).is_dir()]
    return choices[0] if len(choices)==1 else "generic"
def local_paths(root,target,exe,env):
    return ("# 本项目配置\n\nSkillRoot 为当前文件所在目录。以下路径均相对于 SkillRoot。调用时先解析为绝对路径，解释器统一加 -B -X utf8。\n\n"
        +"- Workspace = "+relative(target,root)+"\n- PythonExe = "+relative(target,exe)+"\n- Report = "+relative(target,env/"report.json")+"\n"
        +"\n专业软件以实际接口回读为准。新建业务项目须选未占用子目录，不在技能或运行环境内存作业。\n")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("command",choices=["check","plan","install"])
    p.add_argument("--workspace",type=Path)
    p.add_argument("--agent",choices=["auto",*PROFILES],default="auto")
    p.add_argument("--online",action="store_true",help="Use an isolated venv and install binary wheels from PyPI")
    a=p.parse_args()
    need(sys.version_info>=(3,11),"Python 3.11+ required")
    data=verify()
    print("Manifest OK:",data["edition"],len(data["files"]),"files",flush=True)
    if a.command=="check":return
    root=(a.workspace or HERE/"Studio").expanduser().resolve()
    need(root.parent!=root and root!=Path.home().resolve(),"Choose a dedicated workspace, not a drive or home")
    need(root==HERE/"Studio" or not root.is_relative_to(HERE),"Keep production outside the kit")
    agent=select(a.agent,root)
    target=root/PROFILES[agent]/NAME
    env=root/".design-dispatch"/("win64-v4" if data["edition"]=="win64" else "venv-v4")
    for d in (target,env):
        need(d.resolve()==d and d.resolve().is_relative_to(root),"Refuse redirected install path")
    win=data["edition"]=="win64"
    if win:need(os.name=="nt" and platform.machine().upper() in ("AMD64","X86_64"),"Use Lite edition on this OS")
    exe=env/("runtime/python.exe" if win else ("venv/Scripts/python.exe" if os.name=="nt" else "venv/bin/python"))
    local=local_paths(root,target,exe,env)
    desired=files(HERE/NAME)
    desired["LOCAL.md"]=hashlib.sha256(local.encode()).hexdigest()
    if target.exists():need(target.is_dir() and files(target)==desired,"Existing skill differs. No overwrite. Choose a new workspace.")
    stamp=sha(HERE/"manifest.json")
    if env.exists():
        need((env/"receipt.json").is_file(),"Unmanaged environment. Choose another workspace.")
        receipt=json.loads((env/"receipt.json").read_text(encoding="utf8"))
        need(receipt["release"]==stamp and receipt["runtime"]==files(env/("runtime" if win else "venv"),allow_venv_lib64=not win),"Environment changed. Keep it and use a new workspace.")
    print(json.dumps(dict(agent=agent,target=str(target),workspace=str(root),network="offline" if win or env.exists() else "isolated pip",reuse=target.exists()),ensure_ascii=False),flush=True)
    if a.command=="plan":return
    if not win and not env.exists():need(a.online,"Lite first use requires --online and Python with venv + pip")
    env.parent.mkdir(parents=True,exist_ok=True)
    if not env.exists():
        with tempfile.TemporaryDirectory(dir=env.parent,prefix="building-") as tmp:
            new=Path(tmp)/"env"
            new.mkdir()
            if win:
                shutil.copytree(HERE/"runtime",new/"runtime")
                for whl in sorted((HERE/"wheels").glob("*.whl")):
                    with zipfile.ZipFile(whl) as z:
                        packages=new/"runtime/packages"
                        for member in z.namelist():
                            need((packages/member).resolve().is_relative_to(packages),"Invalid wheel path")
                        z.extractall(packages)
            else:
                run(sys.executable,"-I","-m","venv","--copies",new/"venv")
                py=new/exe.relative_to(env)
                run(py,"-I","-m","pip","--isolated","--no-input","--disable-pip-version-check","install","--only-binary=:all:","--no-compile","--no-cache-dir","--index-url","https://pypi.org/simple","-r",HERE/NAME/"requirements.txt")
            py=new/exe.relative_to(env)
            run(py,"-B","-X","utf8","-c","import numpy, jsonschema, pypdfium2, shapely, ezdxf, ifcopenshell; from ortools.sat.python import cp_model")
            (new/"receipt.json").write_text(json.dumps(dict(release=stamp,runtime=files(new/("runtime" if win else "venv"),allow_venv_lib64=not win))),encoding="utf8")
            new.rename(env)
    def call(*args):return run(exe,"-B","-X","utf8",*args)
    print("Running workflow tests and sample ...",flush=True)
    provisional=target if target.exists() else HERE/NAME
    call(provisional/"tests/test_studio.py")
    call(provisional/"tests/test_review.py")
    for test in ("test_dxf.py","test_ifc.py","test_spatial.py","test_layout.py","test_planning.py","test_concepts.py","test_sync.py","test_merge_ifc.py","test_technical.py","test_delivery.py","test_intake.py","test_handoff.py","test_pipeline.py"):
        call(provisional/"tests"/test)
    with tempfile.TemporaryDirectory(dir=env,prefix="trial-") as tmp:
        proof=json.loads(call(provisional/"scripts/demo.py",Path(tmp)/"example"))
    target.parent.mkdir(parents=True,exist_ok=True)
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=target.parent,prefix="preparing-") as tmp:
            new=Path(tmp)/NAME
            shutil.copytree(HERE/NAME,new,ignore=shutil.ignore_patterns("__pycache__"))
            (new/"LOCAL.md").write_bytes(local.encode())
            need(files(new)==desired,"Skill installation check failed")
            new.rename(target)
    report=json.loads(call(target/"scripts/audit.py","--doctor"))
    profile={key:program(exe_name) for key,exe_name in [("dwg","accoreconsole"),("sdk","SketchUpAPI.dll"),("office","officecli"),("blender","blender")]}
    (env/"detected.json").write_text(json.dumps(profile,ensure_ascii=False,indent=2),encoding="utf8")
    report.update(version=data["version"],review_tests="agreement, waiting, rejection, relocation, packaging",pipeline="R1 blocked / R2 verified / archive and repair tested",agent=agent,skill=str(target),python_executable=str(exe),demo=proof,tests="passed",
        tools_detected_only={name:program(name) for name in ("officecli","ffmpeg","ffprobe","blender","acad","SketchUp","ths")},
        needs_host_check=["subagents","MCP","active documents","licenses","GUI playback"])
    (env/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    (env/"START.md").write_text("请读取 "+relative(env,target/"SKILL.md")+" 与同目录 LOCAL.md，然后按任务书执行。\n",encoding="utf8")
    print("PASS · "+str(target/"SKILL.md")+"\n"+str(env/"report.json")+"\n"+json.dumps(proof,ensure_ascii=False))
if __name__=="__main__":main()
