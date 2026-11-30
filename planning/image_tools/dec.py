import json,base64,re,sys
t=json.load(open(sys.argv[1]))[0]['text']
d=re.search(r'base64,([A-Za-z0-9+/=]+)',t).group(1)
d+='='*(-len(d)%4)
open(sys.argv[2],'wb').write(base64.b64decode(d))
