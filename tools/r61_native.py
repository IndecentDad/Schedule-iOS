"""R61 adaptation of the production R59 Windows native compile and link script."""
import argparse
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import subprocess, time, threading, sys, plistlib, shutil, hashlib, json

parser=argparse.ArgumentParser(description=__doc__)
for name in ('export','managed','work','sdk','llvm','compiler-rt'):
 parser.add_argument('--'+name,type=lambda p:Path(p).resolve(),required=True)
args=parser.parse_args()
ROOT,SDK,LLVM,WORK=args.export,args.sdk,args.llvm,args.work
if not (args.managed/'managed.complete').is_file():
 raise SystemExit('Standalone managed replay is incomplete')
if (WORK/'r61-native-manifest.json').exists():
 raise SystemExit('Native stage is already complete')
APP=WORK/'Payload'/'ScheduleI.app'
FW=APP/'Frameworks'/'UnityFramework.framework'
inputs=hashlib.sha256(Path(__file__).read_bytes())
for kind,root in (('Export',ROOT),('Managed',args.managed/'Cpp')):
 for path in sorted(root.rglob('*')):
  if path.is_file() and path.suffix.lower() in ('.c','.m','.cpp','.mm','.h','.hpp','.inc','.pch','.inl','.a'):
   inputs.update((kind+'/'+path.relative_to(root).as_posix()).encode()+b'\0')
   with path.open('rb') as stream: inputs.update(hashlib.file_digest(stream,'sha256').digest())
for path in (args.compiler_rt, SDK/'SDKSettings.plist', LLVM/'clang++.exe'):
 with path.open('rb') as stream: inputs.update(hashlib.file_digest(stream,'sha256').digest())
key=inputs.hexdigest()
NATIVE=WORK/'objects'/key/'native'
IL2CPP=WORK/'objects'/key/'il2cpp'
WORK.mkdir(parents=True,exist_ok=True)
shutil.copy2(args.compiler_rt,WORK/'libclang_rt.ios.a')
for p in (WORK,APP,FW,NATIVE,IL2CPP): p.mkdir(parents=True,exist_ok=True)
if not SDK.exists() or not (ROOT/'Data').exists(): raise SystemExit('preflight: SDK or exported Unity Data missing')
settings=plistlib.load(open(SDK/'SDKSettings.plist','rb'))
print('R48C_SDK27_PREFLIGHT sdkVersion='+str(settings.get('Version'))+' productBuild='+str(settings.get('ProductBuildVersion'))+' minOS=12.0 project='+str(ROOT),flush=True)
if str(settings.get('Version'))!='27.2': raise SystemExit('unexpected SDK version')
classes=ROOT/'Classes'; libroot=ROOT/'Libraries'; ilroot=ROOT/'Il2CppOutputProject'/'IL2CPP'; gensrc=args.managed/'Cpp'
incs=[ROOT,classes,*[p for p in classes.iterdir() if p.is_dir()],libroot,libroot/'bdwgc'/'include',libroot/'Plugins'/'iOS',libroot/'com.unity.inputsystem'/'InputSystem'/'Plugins'/'iOS',gensrc,ilroot/'libil2cpp',ilroot/'libil2cpp'/'pch',ilroot/'external'/'baselib'/'Include',ilroot/'external'/'baselib'/'Platforms'/'IOS'/'Include',libroot/'external'/'baselib'/'Platforms'/'IOS'/'Include']
for name in ('UnityAppController.h','RenderPluginDelegate.h','UndefinePlatforms.h','RedefinePlatforms.h'):
 src=classes/name
 if src.exists(): (ROOT/'UnityFramework'/name).write_bytes(src.read_bytes())

def compile_stage(label,sources,outdir,il2cpp=False):
 start=time.monotonic(); deadline=start+25*60; active=[]; lock=threading.Lock(); errors=[]; done=0
 def one(i,src):
  suffix=src.suffix.lower(); obj=outdir/(f'{i:04d}-{src.stem}.o')
  compiler=LLVM/('clang.exe' if suffix in ('.c','.m') else 'clang++.exe')
  cmd=[str(compiler),'-target','arm64-apple-ios27.2','-isysroot',str(SDK),'-Os','-fno-strict-overflow','-DUNITY_VERSION_VER=2022','-DUNITY_VERSION_MAJ=3','-DUNITY_VERSION_MIN=62','-DIL2CPP_TARGET_IOS=1','-DBASELIB_INLINE_NAMESPACE=il2cpp_baselib']
  if il2cpp:
   cmd+=['-DRUNTIME_IL2CPP=1']
  if suffix in ('.mm','.m'):
   cmd+=['-fblocks','-fobjc-arc','-fobjc-runtime=ios-12.0','-include',str(classes/'Prefix.pch')]
  if suffix in ('.cpp','.mm'):
   cmd+=['-std=c++14','-fexceptions','-fno-rtti']
  cmd += ['-I'+str(p) for p in incs if p.exists()]
  partial=obj.with_suffix('.partial')
  cmd += ['-c',str(src),'-o',str(partial)]
  (outdir/(obj.stem+'.args.json')).write_text(json.dumps(cmd),encoding='utf-8')
  proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace')
  with lock: active.append(proc)
  try: out,_=proc.communicate(timeout=15*60)
  except subprocess.TimeoutExpired:
   proc.kill(); out,_=proc.communicate(); return (i,src,obj,124,'single-source timeout 900s\n'+out[-9000:])
  finally:
   with lock:
    if proc in active: active.remove(proc)
  if not proc.returncode: partial.replace(obj)
  return (i,src,obj,proc.returncode,out[-9000:] if proc.returncode else '')
 files=sorted(sources)
 indexed=[(i,src) for i,src in enumerate(files,1)]
 pending=[]
 for i,src in indexed:
  obj=outdir/(f'{i:04d}-{src.stem}.o')
  if not obj.exists() or obj.stat().st_size==0: pending.append((i,src))
 done=len(indexed)-len(pending)
 print(f'R48C_{label}_BEGIN files={len(files)} cached={done} pending={len(pending)} workers=4 optimization=Os sdk=27.2',flush=True)
 with ThreadPoolExecutor(max_workers=4) as pool:
  futures={pool.submit(one,i,src):(i,src) for i,src in pending}
  last_report=start
  while futures:
   if time.monotonic()>deadline:
    with lock:
     for proc in list(active):
      try: proc.kill()
      except Exception: pass
    for f in futures: f.cancel()
    raise SystemExit(f'R48C_{label}_STAGE_BUDGET_EXCEEDED seconds=1500 completed={done}/{len(files)}')
   finished,_=wait(futures,timeout=10,return_when=FIRST_COMPLETED)
   for f in finished:
    futures.pop(f,None); i,src,obj,rc,out=f.result(); done+=1
    if rc:
     errors.append((i,src,rc,out))
     with lock:
      for proc in list(active):
       try: proc.kill()
       except Exception: pass
     for pending in futures: pending.cancel()
     for err in errors: print(f'R48C_{label}_FAIL index={err[0]}/{len(files)} rc={err[2]} source={err[1]}\n{err[3]}',flush=True)
     raise SystemExit(rc)
   if time.monotonic()-last_report>=15 or done==len(files):
    print(f'R48C_{label}_PROGRESS completed={done}/{len(files)} elapsed_s={time.monotonic()-start:.1f}',flush=True); last_report=time.monotonic()
 print(f'R48C_{label}_SUCCESS objects={done} elapsed_s={time.monotonic()-start:.1f}',flush=True)
 return time.monotonic()-start

ilfiles=[*gensrc.rglob('*.cpp'),*gensrc.rglob('*.c')]
compile_stage('IL2CPP',ilfiles,IL2CPP,True)
allnative=[*classes.rglob('*.mm'),*classes.rglob('*.m'),*classes.rglob('*.cpp'),*libroot.rglob('*.mm'),*libroot.rglob('*.m'),*libroot.rglob('*.cpp'),*(ROOT/'MainApp').rglob('*.mm')]
allnative=[p for p in allnative if not p.name.endswith(('+tvOS.mm','+visionOS.mm')) and p.name!='ScheduleOneIOSSceneLifecycle.mm']
allnative=sorted(allnative)
compile_stage('NATIVE',allnative,NATIVE,False)
# R48d compiles one new scene delegate source while reusing every cached R48c object.
scene_src=libroot/'Plugins'/'iOS'/'ScheduleOneIOSSceneLifecycle.mm'
scene_obj=NATIVE/'R48f-ScheduleOneIOSSceneLifecycle.o'
scene_cmd=[str(LLVM/'clang++.exe'),'-target','arm64-apple-ios27.2','-isysroot',str(SDK),'-Os','-DUNITY_VERSION_VER=2022','-DUNITY_VERSION_MAJ=3','-DUNITY_VERSION_MIN=62','-DIL2CPP_TARGET_IOS=1','-DBASELIB_INLINE_NAMESPACE=il2cpp_baselib','-fblocks','-fobjc-arc','-fobjc-runtime=ios-12.0','-include',str(classes/'Prefix.pch'),'-std=c++14','-fexceptions','-fno-rtti']
scene_cmd += ['-I'+str(p) for p in incs if p.exists()]
scene_cmd += ['-c',str(scene_src),'-o',str(scene_obj)]
print('R48F_SCENE_DELEGATE_COMPILE_BEGIN source='+str(scene_src),flush=True)
scene_compile=subprocess.run(scene_cmd,capture_output=True,text=True,errors='replace',timeout=300)
if scene_compile.returncode: raise SystemExit('R48F_SCENE_DELEGATE_COMPILE_FAIL\n'+scene_compile.stdout[-8000:]+scene_compile.stderr[-8000:])
print('R48F_SCENE_DELEGATE_COMPILE_SUCCESS bytes='+str(scene_obj.stat().st_size),flush=True)
# UnityAppController.mm changed after the R48c native cache was created. Force a source rebuild;
# the index-named R48c object is intentionally retained but excluded from this link.
controller_src=classes/'UnityAppController.mm'
controller_obj=NATIVE/'R48f-UnityAppController.o'
controller_cmd=[str(LLVM/'clang++.exe'),'-target','arm64-apple-ios27.2','-isysroot',str(SDK),'-Os','-DUNITY_VERSION_VER=2022','-DUNITY_VERSION_MAJ=3','-DUNITY_VERSION_MIN=62','-DIL2CPP_TARGET_IOS=1','-DBASELIB_INLINE_NAMESPACE=il2cpp_baselib','-fblocks','-fobjc-arc','-fobjc-runtime=ios-12.0','-include',str(classes/'Prefix.pch'),'-std=c++14','-fexceptions','-fno-rtti']
controller_cmd += ['-I'+str(p) for p in incs if p.exists()]
controller_cmd += ['-c',str(controller_src),'-o',str(controller_obj)]
print('R48F_CONTROLLER_SOURCE_REBUILD_BEGIN source='+str(controller_src)+' cacheBypass=true',flush=True)
controller_compile=subprocess.run(controller_cmd,capture_output=True,text=True,errors='replace',timeout=300)
if controller_compile.returncode: raise SystemExit('R48F_CONTROLLER_SOURCE_REBUILD_FAIL\n'+controller_compile.stdout[-8000:]+controller_compile.stderr[-8000:])
print('R48F_CONTROLLER_SOURCE_REBUILD_SUCCESS bytes='+str(controller_obj.stat().st_size),flush=True)
AR=LLVM/'llvm-ar.exe'; CLANG=LLVM/'clang++.exe'; OBJDUMP=LLVM/'llvm-objdump.exe'; NM=LLVM/'llvm-nm.exe'; STRIP=LLVM/'llvm-strip.exe'
game=WORK/'libGameAssembly.a'; objs=sorted(IL2CPP.glob('*.o'))
if len(objs)!=len(ilfiles): raise SystemExit(f'IL2CPP archive member mismatch expected={len(ilfiles)} actual={len(objs)}')
if game.exists(): game.unlink()
for batch_index,start in enumerate(range(0,len(objs),48)):
 batch=objs[start:start+48]; operation='rcs' if batch_index==0 else 'q'
 res=subprocess.run([str(AR),operation,str(game),*map(str,batch)],capture_output=True,text=True)
 if res.returncode: print('R48C_ARCHIVE_FAIL batch='+str(batch_index)+' '+res.stdout+res.stderr); raise SystemExit(res.returncode)
res=subprocess.run([str(AR),'s',str(game)],capture_output=True,text=True)
if res.returncode: print('R48C_ARCHIVE_INDEX_FAIL '+res.stdout+res.stderr); raise SystemExit(res.returncode)

# Validate the actual Apple iOS compiler runtime supplying the platform-availability helper.
clang_rt=WORK/'libclang_rt.ios.a'
if not clang_rt.exists(): raise SystemExit('required Apple iOS compiler-rt archive missing: '+str(clang_rt))
rt_symbols=subprocess.run([str(NM),'-g',str(clang_rt)],capture_output=True,text=True,errors='replace')
if rt_symbols.returncode or '___isPlatformVersionAtLeast' not in rt_symbols.stdout:
 raise SystemExit('compiler-rt does not define __isPlatformVersionAtLeast')
frameworks=['Metal','Security','MediaToolbox','CoreText','AudioToolbox','AVKit','CFNetwork','CoreGraphics','CoreMedia','CoreVideo','Foundation','OpenAL','QuartzCore','SystemConfiguration','UIKit']
allnative=sorted(allnative)
appmain=(ROOT/'MainApp'/'main.mm').resolve()
framework_objects=[]
for i,source in enumerate(allnative,1):
 if source.name=='ScheduleOneIOSPreflight.mm' or source.resolve()==appmain: continue
 if source.resolve()==controller_src.resolve():
  framework_objects.append(str(controller_obj)); continue
 obj=NATIVE/(f'{i:04d}-{source.stem}.o')
 if obj.exists(): framework_objects.append(str(obj))
framework_objects.append(str(scene_obj))
if not any(Path(o).name.endswith('-main.o') for o in framework_objects):
 raise SystemExit('UnityFramework Classes/main.mm object missing from link set')
# Match R47 Xcode semantics: Clang driver, strict resolution, dead-strip, original target membership,
# native objects before the static archives, and iPhone-lib before GameAssembly/IL2CPP.
framework_bin=FW/'UnityFramework'; FW.mkdir(parents=True,exist_ok=True)
linkmap=WORK/'UnityFramework-linkmap.txt'
cmd=[str(CLANG),'-target','arm64-apple-ios27.2','-isysroot',str(SDK),'-arch','arm64','-dynamiclib','-stdlib=libc++','-fobjc-arc','-fobjc-link-runtime',
 '-Wl,-platform_version,ios,27.2,27.2','-Wl,-install_name,@rpath/UnityFramework.framework/UnityFramework','-Wl,-current_version,1.0','-Wl,-compatibility_version,1.0','-Wl,-dead_strip','-Wl,-ObjC',
 '-Wl,-rpath,@executable_path/Frameworks','-Wl,-rpath,@loader_path/Frameworks','-Wl,-map,'+str(linkmap),
 '-weak_framework','CoreMotion','-weak_framework','AVFoundation','-weak_framework','GameController']
for fwname in frameworks: cmd += ['-framework',fwname]
cmd += framework_objects+[str(ROOT/'Libraries'/'libiPhone-lib.a'),str(game),'-liconv.2',str(ROOT/'Libraries'/'libil2cpp.a'),str(ROOT/'Libraries'/'baselib.a'),str(clang_rt),'-L'+str(ROOT/'Libraries'),'-L'+str(WORK),'-o',str(framework_bin)]
linkstart=time.monotonic(); print('R48C_FRAMEWORK_LINK_BEGIN nativeObjects='+str(len(framework_objects))+' il2cppObjects='+str(len(objs))+' sdk=27.2 undefined=error archiveOrder=R47 dead_strip=on compiler_rt=Apple',flush=True)
(WORK/'framework-link.args.json').write_text(json.dumps(cmd),encoding='utf-8')
p=subprocess.run(cmd,capture_output=True,text=True,errors='replace',timeout=600)
if p.returncode: print('R48C_FRAMEWORK_LINK_FAIL rc='+str(p.returncode)+'\n'+p.stdout[-10000:]+'\n'+p.stderr[-10000:],flush=True); raise SystemExit(p.returncode)
print('R48C_FRAMEWORK_LINK_SUCCESS bytes='+str(framework_bin.stat().st_size)+' elapsed_s='+str(time.monotonic()-linkstart),flush=True)
# App executable and preflight are linked separately from UnityFramework.
appobj=next((NATIVE/(f'{i:04d}-main.o') for i,p in enumerate(allnative,1) if p.resolve()==appmain),None)
preflight=next((NATIVE/(f'{i:04d}-ScheduleOneIOSPreflight.o') for i,p in enumerate(allnative,1) if p.name=='ScheduleOneIOSPreflight.mm'),None)
if appobj is None or not appobj.exists(): raise SystemExit('main application entry-point object not found')
if preflight is None or not preflight.exists(): raise SystemExit('R48 app preflight object not found')
appbin=APP/'ScheduleI'; appmap=WORK/'ScheduleI-linkmap.txt'
cmd=[str(CLANG),'-target','arm64-apple-ios27.2','-isysroot',str(SDK),'-arch','arm64','-stdlib=libc++','-fobjc-arc','-fobjc-link-runtime',
 '-Wl,-platform_version,ios,27.2,27.2','-Wl,-e,_main','-Wl,-dead_strip','-Wl,-ObjC','-Wl,-rpath,@executable_path/Frameworks','-Wl,-map,'+str(appmap),
 '-framework','Foundation','-framework','UIKit','-framework','Security','-F'+str(APP/'Frameworks'),'-framework','UnityFramework',str(appobj),str(preflight),'-o',str(appbin)]
(WORK/'app-link.args.json').write_text(json.dumps(cmd),encoding='utf-8')
p=subprocess.run(cmd,capture_output=True,text=True,errors='replace',timeout=300)
if p.returncode: print('R48C_APP_LINK_FAIL rc='+str(p.returncode)+'\n'+p.stdout[-10000:]+'\n'+p.stderr[-10000:],flush=True); raise SystemExit(p.returncode)
print('R48C_APP_LINK_SUCCESS bytes='+str(appbin.stat().st_size),flush=True)
# Match Xcode Release STRIP_STYLE=debugging (strip -S): remove debug sections only,
# preserving symbol/registration and Objective-C initialization data.
for label,path in [('UnityFramework',framework_bin),('ScheduleI',appbin)]:
 stripped=path.with_name(path.name+'.stripped')
 p=subprocess.run([str(STRIP),'--strip-debug','-o',str(stripped),str(path)],capture_output=True,text=True,errors='replace')
 if p.returncode or not stripped.exists():
  print('R48C_STRIP_FAIL '+label+'\n'+p.stdout[-3000:]+'\n'+p.stderr[-3000:],flush=True); raise SystemExit(p.returncode or 1)
 shutil.move(str(stripped),str(path))
 print('R48C_STRIP_DEBUG_PASS '+label+' bytes='+str(path.stat().st_size),flush=True)
# Verify real SDK metadata and the required IL2CPP startup registration, without dynamic_lookup.
for label,path in [('UnityFramework',framework_bin),('ScheduleI',appbin)]:
 q=subprocess.run([str(OBJDUMP),'--macho','--private-headers',str(path)],capture_output=True,text=True,errors='replace')
 if q.returncode or 'LC_BUILD_VERSION' not in q.stdout or 'sdk 27.2' not in q.stdout or 'minos 27.2' not in q.stdout:
  print('R48C_MACHO_METADATA_FAIL '+label+'\n'+q.stdout[-3000:]+'\n'+q.stderr[-3000:],flush=True); raise SystemExit(3)
 loads=subprocess.run([str(OBJDUMP),'--macho','--dylibs-used',str(path)],capture_output=True,text=True,errors='replace')
 if loads.returncode or 'libswiftCoreMedia.dylib' in loads.stdout:
  print('R48C_MACHO_DEPENDENCY_FAIL '+label+'\n'+loads.stdout[-3000:]+'\n'+loads.stderr[-3000:],flush=True); raise SystemExit(4)
 print('R48C_MACHO_DEPENDENCY_PASS '+label+' no libswiftCoreMedia back-deployment dependency',flush=True)
 print('R48C_MACHO_METADATA_PASS '+label+' '+next((line.strip() for line in q.stdout.splitlines() if 'LC_BUILD_VERSION' in line),''),flush=True)
framework_symbols=subprocess.run([str(NM),'-a','--format=posix',str(framework_bin)],capture_output=True,text=True,errors='replace')
if framework_symbols.returncode or '_g_CodegenRegistration' not in framework_symbols.stdout or ' U _g_CodegenRegistration' in framework_symbols.stdout:
 raise SystemExit('IL2CPP code registration missing or unresolved in linked UnityFramework')
undefined=subprocess.run([str(NM),'-u','--format=posix',str(framework_bin)],capture_output=True,text=True,errors='replace')
if undefined.returncode or any(s in undefined.stdout for s in ('_g_CodegenRegistration','_AppControllerClassName')):
 raise SystemExit('forbidden unresolved Unity startup symbol in UnityFramework')
print('R48C_IL2CPP_REGISTRATION_PASS _g_CodegenRegistration defined; no unresolved framework startup symbols',flush=True)
print('R48C_FULL_PLAYER_SDK27_LINK_SUCCESS',flush=True)

outputs={}
for path in (appbin,framework_bin):
 with path.open('rb') as stream: digest=hashlib.file_digest(stream,'sha256').hexdigest()
 outputs[path.name]={'bytes':path.stat().st_size,'sha256':digest}
(WORK/'r61-native-manifest.json').write_text(json.dumps({'input_sha256':key,'binaries':outputs},indent=2),encoding='utf-8')
