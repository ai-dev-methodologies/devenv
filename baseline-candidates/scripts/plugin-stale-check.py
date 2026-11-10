import argparse,json,os,subprocess
# Report enabled plugins whose installed commit differs from the marketplace source.
ap=argparse.ArgumentParser(description='Report enabled plugins whose installed copy is older than their source.')
ap.add_argument('--skip',action='append',default=[],metavar='NAME',help='skip plugin keys containing NAME (repeatable)')
args=ap.parse_args()
H=os.path.expanduser('~/.claude/plugins')
ip=json.load(open(f'{H}/installed_plugins.json'))['plugins']
km=json.load(open(f'{H}/known_marketplaces.json'))
# disabled plugins are skipped: reinstalling one would enable it
enabled=json.load(open(os.path.expanduser('~/.claude/settings.json'))).get('enabledPlugins',{})
EX=sum((['-x',x] for x in ('.git','node_modules','.in_use','.orphaned_at','.DS_Store','LICENSE')),[])
for k,arr in sorted(ip.items()):
    if any(s in k for s in args.skip) or not enabled.get(k): continue
    name,mk=k.split('@'); e=arr[0]; sha=e.get('gitCommitSha') or ''
    if mk not in km:
        print(f"MISSING {k:45} marketplace {mk} is not known"); continue
    loc=km[mk]['installLocation']
    p=next((x for x in json.load(open(f'{loc}/.claude-plugin/marketplace.json'))['plugins'] if x['name']==name),None)
    if p is None:
        print(f"MISSING {k:45} not listed in marketplace {mk}"); continue
    src=p['source']
    if isinstance(src,dict):
        url=src.get('url') or f"https://github.com/{src['repo']}.git"
        up=(subprocess.run(['git','ls-remote',url,src.get('ref','HEAD')],capture_output=True,text=True,timeout=60).stdout.split() or ['?'])[0]
        stale=not sha.startswith(up)
    elif src in ('./','.'):
        up=subprocess.run(['git','-C',loc,'rev-parse','HEAD'],capture_output=True,text=True).stdout.strip()
        stale=not sha.startswith(up[:9])
    else:
        r=subprocess.run(['diff','-rq',e['installPath'],os.path.normpath(os.path.join(loc,src))]+EX,capture_output=True,text=True).stdout
        up=f'diff:{len(r.splitlines())}'; stale=bool(r.strip())
    print(f"{'STALE' if stale else 'ok   '} {k:45} ver={e['version']:14} inst={sha[:9]:9} upstream={up[:9]}")
