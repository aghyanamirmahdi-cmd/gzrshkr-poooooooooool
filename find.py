import json,glob,collections
done={i['question']['id'] for f in glob.glob('data/revisions/*.json') for i in json.load(open(f))}
rem=[]
for f in sorted(glob.glob('data/questions_*.json')):
    for q in json.load(open(f)):
        if q['id'] not in done: rem.append((f,q))
