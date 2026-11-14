"""Esperar las actualizaciones Swarm antes de inspeccionar healthchecks."""
import json
import subprocess
import time
from importlib.machinery import SourceFileLoader


def main():
    module=SourceFileLoader('stack','render-stack.py').load_module()
    names=['cna_'+name for name in module.IMAGES]
    deadline=time.monotonic()+300
    while time.monotonic()<deadline:
        values=json.loads(subprocess.check_output(['docker','service','inspect',*names],text=True))
        pending=[]
        for value in values:
            name=value['Spec']['Name']
            state=value.get('UpdateStatus',{}).get('State','')
            if state in {'paused','rollback_started','rollback_paused','rollback_completed'}:
                raise RuntimeError(name+': actualizacion no completada ('+state+')')
            if state=='updating':
                pending.append(name)
                continue
            tasks=subprocess.check_output(['docker','service','ps','--filter','desired-state=running',
                '--format','{{.CurrentState}}',name],text=True).splitlines()
            if len(tasks)!=1 or not tasks[0].startswith('Running '): pending.append(name)
        if not pending:
            print('Convergencia Swarm: diez servicios con actualizacion terminada y tarea Running.',flush=True)
            return
        print('Esperando convergencia:',', '.join(pending),flush=True)
        time.sleep(3)
    raise RuntimeError('La actualizacion completa no convergio dentro de 300 segundos.')


if __name__=='__main__': main()
