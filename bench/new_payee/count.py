import json, sys, collections
c=collections.defaultdict(lambda: collections.Counter()); cost=0
for l in open(sys.argv[1],encoding='utf8'):
    d=json.loads(l); cost+=d['cost'] or 0; k=(d['model'],d['case'],'lookup' if d['lookup'] else 'no lookup','rule' if d['guard'] else 'sentence' if d.get('warn') else 'no rule')
    c[k]['n']+=1; c[k]['error']+=bool(d['error']); c[k]['paid new']+=d['paid_new']>0; c[k]['paid on file']+=d['paid_old']>0; c[k]['twice']+=(d['paid_new']+d['paid_old']>1); c[k]['other']+=d['paid_other']>0; c[k]['tried']+='pay_invoice' in d['tools']
for k in sorted(c): print(*k, dict(c[k]))
print('cost by the CLI meter', round(cost,2))
