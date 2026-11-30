#!/usr/bin/env python3
"""Package an already built Mauve ARM64 locally on macOS. No sudo or downloads."""
import os, sys, subprocess as sp, shutil, tempfile, plistlib, re, random
from pathlib import Path

def run(*args, capture=False, cwd=None, env=None):
    return sp.run([str(x) for x in args], check=True, cwd=cwd, env=env,
                  stdout=sp.PIPE if capture else None, text=True).stdout

def arch(p):
    return run('lipo','-archs',p,capture=True).strip().split()

def arm(p):
    if 'arm64' not in arch(p): raise RuntimeError(f'Not ARM64: {p}')

def deps(p):
    return [line.strip().split(' (compatibility version',1)[0] for line in run('otool','-L',p,capture=True).splitlines()[1:] if ' (compatibility version' in line]

def dylib_id(p):
    lines=run('otool','-D',p,capture=True).splitlines()
    return lines[1].strip() if len(lines)>1 else None

def rpaths(p):
    return re.findall(r'\n\s*cmd LC_RPATH\s*\n\s*cmdsize \d+\s*\n\s*path (.*?) \(offset \d+\)',run('otool','-l',p,capture=True))

def system(p): return p.startswith(('/usr/lib/','/System/Library/'))

if sys.platform != 'darwin' or os.uname().machine != 'arm64':
    sys.exit('Run on your Apple Silicon Mac, from a native terminal.')
home=Path.home(); prefix=home/'.local/mauve-arm'; original=Path('/Applications/Mauve.app/Contents')
java=Path(run('/usr/libexec/java_home','-v','1.8','-a','arm64',capture=True).strip())
if (java/'jre/bin/java').is_file(): java=java/'jre'
arm(java/'bin/java')
for n in ('progressiveMauve','mauveAligner'): arm(prefix/'bin'/n)
output=home/'Desktop/Mauve-ARM64-local'; output.mkdir(exist_ok=True)
app=output/'Mauve ARM.app'; zipfile=output/'Mauve-ARM64.zip'
if app.exists() or zipfile.exists(): sys.exit(f'Existing package in {output}; move it aside before rerunning.')
with tempfile.TemporaryDirectory(prefix='mauve-package-') as td:
    stage=Path(td)/'Mauve ARM.app'; c=stage/'Contents'; mac=c/'MacOS'; fw=c/'Frameworks'; res=c/'Resources'
    for d in (mac,fw,res): d.mkdir(parents=True,exist_ok=True)
    for n in ('Java','Resources'):
        if (original/n).exists(): run('ditto',original/n,c/n)
    print('Copying ARM Java runtime...',flush=True)
    run('ditto',java,res/'JavaRuntime')
    for name in ('LICENSE','LICENSE.txt','ASSEMBLY_EXCEPTION','THIRD_PARTY_README','THIRD_PARTY_README.txt','DISCLAIMER'):
        if (java.parent/name).is_file() and not (res/'JavaRuntime'/name).exists(): shutil.copy2(java.parent/name,res/'JavaRuntime'/name)
    # Preserve the original icons and file associations, but discard legacy Java launcher configuration.
    info=plistlib.loads((original/'Info.plist').read_bytes())
    for k in ('Java','JVMRuntime','JVMMainClassName','JVMOptions','JVMArguments','JVMVersion','LSArchitecturePriority','LSRequiresNativeExecution','LSMinimumSystemVersionByArchitecture','CFBundleSignature','CFBundleTypeIconFile'):
        info.pop(k,None)
    info.update(CFBundleExecutable='MauveLauncher',CFBundleIdentifier='org.gel.mauve.arm64.local',CFBundleName='Mauve ARM',CFBundleDisplayName='Mauve ARM',LSRequiresNativeExecution=True)
    (c/'Info.plist').write_bytes(plistlib.dumps(info))
    # Copy just the actual dylib closure. Use short @rpath references, and the
    # executable's bundled Frameworks search path for the transitive closure.
    entries={}; by_name={}; pending=[]
    def add(src,dest):
        arm(src); shutil.copy2(src,dest,follow_symlinks=True); dest.chmod(0o755)
        entries[dest]=src; pending.append(dest)
    for n in ('progressiveMauve','mauveAligner'): add(prefix/'bin'/n,mac/n)
    def expand(s,src):
        return s.replace('@loader_path',str(src.parent)).replace('@executable_path',str(prefix/'bin'))
    def resolve(ref,src):
        if ref.startswith('@rpath/'):
            suffix=ref[len('@rpath/'):]
            candidates=[Path(expand(r,src))/suffix for r in rpaths(src)] + [prefix/'lib'/suffix]
        elif ref.startswith(('@loader_path/','@executable_path/')): candidates=[Path(expand(ref,src))]
        elif ref.startswith('/'): candidates=[Path(ref)]
        else: candidates=[prefix/'lib'/ref]
        for p in candidates:
            if p.is_file(): return p
        raise RuntimeError(f'Cannot resolve {ref} from {src}; tried {candidates}')
    changes={}
    while pending:
        dest=pending.pop(0); src=entries[dest]; ident=dylib_id(src) if dest.parent==fw else None; refs={}
        for ref in deps(src):
            if ref==ident or system(ref): continue
            path=resolve(ref,src)
            if system(str(path)): refs[ref]=str(path); continue
            basename=path.name; target=fw/basename
            if basename in by_name and by_name[basename].resolve()!=path.resolve():
                raise RuntimeError(f'Dylib basename collision: {basename}')
            if basename not in by_name:
                by_name[basename]=path; add(path,target)
            refs[ref]='@rpath/'+basename
        changes[dest]=refs
    print(f'Relocating {len(by_name)} dynamic libraries...',flush=True)
    for dest,src in entries.items():
        # Existing signatures are invalidated by load-command changes.
        sp.run(['codesign','--remove-signature',str(dest)],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
        args=[]
        if dest.parent==fw: args+=['-id','@rpath/'+dest.name]
        for old,new in changes[dest].items():
            if old!=new: args+=['-change',old,new]
        old_paths=list(dict.fromkeys(rpaths(dest)))
        desired='@executable_path/../Frameworks' if dest.parent==mac else '@loader_path'
        if desired not in old_paths:
            if old_paths: args+=['-rpath',old_paths.pop(0),desired]
            elif dest.parent==mac: args+=['-add_rpath',desired]
            # Libraries without an LC_RPATH inherit the executable search path.
        for rp in old_paths:
            if rp!=desired: args+=['-delete_rpath',rp]
        if args: run('install_name_tool',*args,dest)
        run('codesign','--force','--sign','-',dest)
    for dest in entries:
        for ref in deps(dest):
            if system(ref): continue
            if not ref.startswith('@rpath/') or not (fw/ref[len('@rpath/'):]).is_file():
                raise RuntimeError(f'Non-portable library reference in {dest}: {ref}')
    # Native launcher, instead of the original Intel JavaAppLauncher or shell script.
    launcher=Path(td)/'launcher.c'
    launcher.write_text(r'''#include <mach-o/dyld.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int main(int argc, char **argv) {
    char raw[PATH_MAX], path[PATH_MAX], java[PATH_MAX], cp[PATH_MAX], envpath[PATH_MAX*2];
    uint32_t n=sizeof(raw);
    if (_NSGetExecutablePath(raw,&n) || !realpath(raw,path)) return 1;
    char *slash=strrchr(path,'/'); if (!slash) return 1; *slash=0;
    if(chdir(path)) return 1;
    snprintf(java,sizeof(java),"%s/../Resources/JavaRuntime/bin/java",path);
    snprintf(cp,sizeof(cp),"%s/../Java/*",path);
    const char *old=getenv("PATH");
    snprintf(envpath,sizeof(envpath),"%s:%s",path,old?old:"/usr/bin:/bin"); setenv("PATH",envpath,1);
    unsetenv("JAVA_HOME");
    char **a=calloc((size_t)argc+8,sizeof(char*)); if(!a) return 1;
    int i=0; a[i++]=java; a[i++]="-Xmx4g"; a[i++]="-Xdock:name=Mauve ARM"; a[i++]="-cp"; a[i++]=cp;
    a[i++]="org.gel.mauve.gui.Mauve";
    for(int j=1;j<argc;j++) a[i++]=argv[j];
    execv(java,a); perror("Mauve Java launcher"); return 1;
}''')
    run('clang','-arch','arm64','-O2',launcher,'-o',mac/'MauveLauncher')
    run('codesign','--force','--sign','-',mac/'MauveLauncher')
    run('codesign','--force','--sign','-',stage)
    # Audit runtime and all Mach-O files, and reject any external symlinks.
    for p in c.rglob('*'):
        if p.is_symlink():
            if not p.exists() or c.resolve() not in p.resolve().parents:
                raise RuntimeError(f'External or broken symlink: {p} -> {os.readlink(p)}')
        elif p.is_file():
            with p.open('rb') as f: magic=f.read(4)
            if magic in (b'\xcf\xfa\xed\xfe',b'\xfe\xed\xfa\xcf',b'\xce\xfa\xed\xfe',b'\xfe\xed\xfa\xce'):
                arm(p)
            elif magic in (b'\xca\xfe\xba\xbe',b'\xbe\xba\xfe\xca',b'\xca\xfe\xba\xbf',b'\xbf\xba\xfe\xca'):
                # Java .class files also begin with CAFEBABE.
                if 'Mach-O' in run('file','-b',p,capture=True): arm(p)
    # Run the portable engine in a different working directory, with a clean env.
    print('Testing bundled runtime and aligner...',flush=True)
    env={k:v for k,v in os.environ.items() if not k.startswith(('DYLD_','CONDA_','MAMBA_')) and k!='JAVA_HOME'}
    env['PATH']='/usr/bin:/bin:/usr/sbin:/sbin'
    run(res/'JavaRuntime/bin/java','-version',env=env)
    test=Path(td)/'test'; test.mkdir(); random.seed(42)
    a=''.join(random.choices('ACGT',k=20000)); b=a[:8000]+'ATGCGTAC'+a[8000:]
    for n,s in ((1,a),(2,b)): (test/f'seq{n}.fasta').write_text(f'>seq{n}\n{s}\n')
    run(mac/'progressiveMauve','--output=test.xmfa','seq1.fasta','seq2.fasta',cwd=test,env=env)
    seqs={}; key=None
    for line in (test/'test.xmfa').read_text().splitlines():
        if line.startswith('>'):
            key=line.split()[1].split(':')[0]; seqs.setdefault(key,'')
        elif line.startswith('='): key=None
        elif key and not line.startswith('#'): seqs[key]+=line.strip()
    x,y=seqs['1'],seqs['2']
    if not (len(x)==len(y)==20008 and x.count('-')==8 and y.count('-')==0 and x.replace('-','')==a and y==b and all(i==j for i,j in zip(x,y) if i!='-' and j!='-')):
        raise RuntimeError('Packaged alignment failed correctness check')
    print('PASS: packaged alignment is correct',flush=True)
    run('ditto',stage,app)
    run('ditto','-c','-k','--keepParent',app,zipfile)
print(f'\nApp: {app}\nZIP: {zipfile}\nLocal ad-hoc signing only; no notarization. GUI and classic aligner still need testing.')
run('open',output)
