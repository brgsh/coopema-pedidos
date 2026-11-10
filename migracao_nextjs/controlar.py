"""Start/stop only the three ad hoc processes of this isolated environment."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

base=Path(__file__).resolve().parents[2]
selecao=base/'runtime/codigo.json'
versao=json.loads(selecao.read_text())['versao'] if selecao.exists() else 'candidato'
assert versao in ('anterior','candidato')
code=base/('backend-anterior' if versao=='anterior' else 'backend')
runtime=base/'runtime'
estado=runtime/'processos.json'
python='/opt/coopema-pedidos/.venv/bin/python'

if len(sys.argv)==3 and sys.argv[1] in ('recibos','pedidos','fornecimentos','fiscal','financeiro','cooperados','capital','assembleias','atendimento','caderno','trator','gestao','auditoria','administracao','layout') and sys.argv[2] in ('atual','next'):
    destino=runtime/'rotas.json'
    temp=runtime/'rotas.json.novo'
    atual=json.loads(destino.read_text()) if destino.exists() else {'recibos':'atual','pedidos':'atual'}
    atual[sys.argv[1]]=sys.argv[2]
    temp.write_text(json.dumps(atual));temp.replace(destino)
    print('Somente o roteamento de staging de '+sys.argv[1]+' foi definido para '+sys.argv[2]+'.')
elif sys.argv[1:] == ['iniciar']:
    if estado.exists():
        for entry in json.loads(estado.read_text()):
            if Path(f'/proc/{entry["pid"]}').exists():
                raise SystemExit('Há processo registrado. Use parar antes de reiniciar.')
    for port in (19900,19901,19902):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            s.bind(('127.0.0.1',port))
    assert (runtime/'fixture.json').exists(), 'Execute migrar e preparar, em sequência.'
    assert (code/'frontend/.next/BUILD_ID').exists(), 'Compile primeiro o frontend.'
    commands=[('django',[python,str(code/'migracao_nextjs/ambiente.py'),'servir'],code),
              ('next',['node',str(code/'frontend/node_modules/next/dist/bin/next'),'start','--hostname','127.0.0.1','--port','19902'],code/'frontend'),
              ('roteador',['node',str(code/'migracao_nextjs/roteador.mjs')],code)]
    regs=[]
    try:
        for name,cmd,cwd in commands:
            with (runtime/(name+'.log')).open('ab') as log:
                env={k:v for k,v in os.environ.items() if not k.startswith(('DJANGO_','FISCAL_','SEFAZ_','AWS_','COOPEMA_','RECIBOS_'))}
                env['NEXT_TELEMETRY_DISABLED']='1'
                p=subprocess.Popen(cmd,cwd=cwd,stdout=log,stderr=log,start_new_session=True,env=env)
                regs.append({'nome':name,'pid':p.pid,'comando':cmd})
            estado.write_text(json.dumps(regs,indent=2))
        prazo=time.monotonic()+30
        for port in (19901,19902,19900):
            while True:
                try:
                    with socket.create_connection(('127.0.0.1',port),timeout=1):
                        break
                except OSError:
                    if time.monotonic()>=prazo:raise RuntimeError('Um processo de staging não ficou pronto; consulte runtime/*.log.')
                    time.sleep(0.1)
    except BaseException:
        for r in regs:os.killpg(r['pid'],signal.SIGTERM)
        raise
    print('Staging iniciado somente em loopback: http://127.0.0.1:19900/app/')
elif sys.argv[1:] == ['parar']:
    if estado.exists():
        for r in json.loads(estado.read_text()):
            path=Path(f'/proc/{r["pid"]}/cmdline')
            if path.exists():
                atual=path.read_bytes().split(b'\0')[:-1]
                # Next.js changes its process title; verify its listening port's PID separately.
                next_title=r['nome']=='next' and atual and atual[0].startswith(b'next-server (v')
                if atual == [s.encode() for s in r['comando']] or next_title and Path(f'/proc/{r["pid"]}/cwd').resolve()==code/'frontend':
                    os.killpg(r['pid'],signal.SIGTERM)
                else:
                    raise SystemExit('PID reutilizado ou comando diferente; não foi encerrado.')
        estado.unlink()
    print('Somente os processos registrados deste staging foram encerrados.')
else:
    raise SystemExit('Use iniciar ou parar.')
