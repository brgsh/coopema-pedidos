"""Joint local recovery point; call with the production writer stopped. Never restores production."""
import argparse,gzip,hashlib,json,os,shutil,sqlite3,subprocess,tarfile,time
from pathlib import Path
from datetime import datetime,timezone
p=argparse.ArgumentParser();p.add_argument('--banco',required=True);p.add_argument('--midia',required=True);p.add_argument('--destino',required=True);p.add_argument('--campos',required=True);a=p.parse_args();os.umask(0o077)
state=subprocess.check_output(['systemctl','show','coopema-pedidos','-p','ActiveState','--value'],text=True).strip();assert state=='inactive','Pare o gravador antes da captura conjunta.'
db=Path(a.banco).resolve();media=Path(a.midia).resolve();out=Path(a.destino).resolve();assert not out.exists();out.mkdir(parents=True,mode=0o700)
start=time.monotonic();stamp=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S');snapshot=out/'banco.sqlite3'
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def media_hashes():return {str(f.relative_to(media)):sha(f) for f in sorted(media.rglob('*')) if f.is_file()}
original=media_hashes()
with sqlite3.connect('file:'+str(db)+'?mode=ro',uri=True) as src,sqlite3.connect(snapshot) as dst:
 src.backup(dst);assert dst.execute('pragma integrity_check').fetchone()[0]=='ok';assert not dst.execute('pragma foreign_key_check').fetchall()
with snapshot.open('rb') as src,gzip.open(out/('db-'+stamp+'.sqlite3.gz'),'wb') as dst:shutil.copyfileobj(src,dst)
with tarfile.open(out/('arquivos-'+stamp+'.tar.gz'),'w:gz') as tar:tar.add(media,arcname='arquivos')
assert media_hashes()==original,'A mídia mudou durante a captura.'
recovery=out/'restauracao-verificada';recovery.mkdir(mode=0o700)
with gzip.open(out/('db-'+stamp+'.sqlite3.gz'),'rb') as src,(recovery/'db.sqlite3').open('wb') as dst:shutil.copyfileobj(src,dst)
assert sha(recovery/'db.sqlite3')==sha(snapshot)
with tarfile.open(out/('arquivos-'+stamp+'.tar.gz')) as tar:tar.extractall(recovery,filter='data')
assert {str(f.relative_to(recovery/'arquivos')):sha(f) for f in (recovery/'arquivos').rglob('*') if f.is_file()}==original
refs=0;missing=[];business={}
with sqlite3.connect(recovery/'db.sqlite3') as d:
 assert d.execute('pragma integrity_check').fetchone()[0]=='ok';assert not d.execute('pragma foreign_key_check').fetchall();tables={t[0] for t in d.execute("select name from sqlite_master where type='table'")}
 for table,columns in json.loads(Path(a.campos).read_text()).items():
  if table not in tables:continue
  for column in columns:
   for row in d.execute('select "'+column+'" from "'+table+'" where "'+column+'" is not null and "'+column+'" != ?',('',)):
    refs+=1;value=row[0];target=(recovery/'arquivos'/value).resolve()
    if not target.is_relative_to((recovery/'arquivos').resolve()) or not target.is_file():missing.append({'tabela':table,'campo':column,'referencia':value})
 for table in sorted(tables):
  if table.startswith('sqlite_'):continue
  rows=d.execute('select * from "'+table+'" order by rowid').fetchall();business[table]={'linhas':len(rows),'hash':hashlib.sha256(json.dumps(rows,default=str).encode()).hexdigest()}
manifest={'instante_utc':datetime.now(timezone.utc).isoformat(),'stamp':stamp,'banco_sha256':sha(snapshot),'arquivos':original,'referencias_verificadas':refs,'referencias_ausentes':missing,'tabelas':business,'backup_gzip_sha256':sha(out/('db-'+stamp+'.sqlite3.gz')),'backup_anexos_sha256':sha(out/('arquivos-'+stamp+'.tar.gz')),'tempo_captura_restauracao_segundos':round(time.monotonic()-start,3),'restaurado_em_copia':True,'banco_original_restaurado':False};(out/'MANIFESTO_PRIVADO.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2));summary={k:manifest[k] for k in ['stamp','instante_utc','banco_sha256','referencias_verificadas','tempo_captura_restauracao_segundos','restaurado_em_copia','banco_original_restaurado']};summary.update(arquivos=len(original),referencias_ausentes=len(missing));(out/'RESUMO_CAPTURA.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary))
