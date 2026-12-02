import io,re,hashlib
import streamlit as st
from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string
import engine

st.set_page_config(page_title='Media Pack Builder',page_icon='📷',layout='wide')
APP_VERSION = '1.5.1'
st.title('Media Pack Builder')
st.caption(f'Version {APP_VERSION} · 02/12/2026')
st.caption('Archives documentaires · Recherche multisource · Export ZIP')
sources=st.multiselect('Sources',['Wikimedia Commons','Openverse','Geograph','Europeana','National Library of Scotland','Pexels','Pixabay'],default=['Wikimedia Commons','Openverse','Geograph','Europeana','National Library of Scotland','Pexels','Pixabay'])
import os
try:
    saved_key=st.secrets.get('EUROPEANA_API_KEY','')
except Exception:
    saved_key=''
saved_key=saved_key or os.getenv('EUROPEANA_API_KEY','')
europeana_key=''
if 'Europeana' in sources:
    if saved_key:
        europeana_key=saved_key
        st.success('Europeana : clé API configurée')
    else:
        europeana_key=st.text_input('Clé API Europeana (facultative)',type='password')

st.caption('Geograph (recherche textuelle), Europeana sans clé et NLS : recherche via Openverse, couverture partielle. Liens vers les archives pour compléter.')
def config_key(name,label):
    try: value=st.secrets.get(name,'')
    except Exception: value=''
    value=value or os.getenv(name,'')
    if value:
        st.caption(label+' : configurée')
        return value
    return st.text_input(label,type='password')
with st.expander('Configuration IA et banques d’images'):
    use_ai=st.checkbox('Optimiser les recherches avec OpenAI',value=True)
    ai_key=config_key('OPENAI_API_KEY','Clé OpenAI') if use_ai else ''
    ai_model=st.text_input('Modèle OpenAI','gpt-4o-mini')
    pexels_key=config_key('PEXELS_API_KEY','Clé Pexels') if 'Pexels' in sources else ''
    pixabay_key=config_key('PIXABAY_API_KEY','Clé Pixabay') if 'Pixabay' in sources else ''
    st.caption('Seules la consigne de la ligne et sa requête sont envoyées à OpenAI. Les appels API peuvent être facturés. Les images stock sont réservées aux illustrations génériques.')
st.subheader('État des services')
if not use_ai:
    st.info('OpenAI : désactivé manuellement — recherche classique.')
elif ai_key:
    st.success('OpenAI : clé configurée — optimisation IA activée (validité non encore vérifiée).')
else:
    st.warning('OpenAI : clé API manquante — recherche classique, sans IA.')
if st.button('Tester la connexion OpenAI',disabled=not bool(ai_key)):
    try:
        test=engine.ai_plan('Railway tracks in fog','railway tracks in fog',ai_key,ai_model)
        if not test.get('queries'): raise ValueError('Réponse vide')
        st.success('OpenAI : connexion vérifiée, moteur IA opérationnel.')
    except Exception:
        st.error('OpenAI : test échoué — vérifier la clé, le modèle et les crédits API.')
for provider,provider_key in [('Pexels',pexels_key),('Pixabay',pixabay_key)]:
    if provider not in sources:
        st.info(provider+' : désactivé — aucune recherche sur cette banque.')
    elif not provider_key:
        st.warning(provider+' : clé API manquante — aucune recherche sur cette banque.')
    else:
        st.success(provider+' : clé configurée — recherche disponible pour les illustrations génériques (validité non vérifiée).')
if 'Europeana' not in sources:
    st.info('Europeana : désactivée.')
elif europeana_key:
    st.success('Europeana : clé configurée — API directe (validité non vérifiée).')
else:
    st.warning('Europeana : clé manquante — API directe non utilisée, recherche indirecte via Openverse.')
for provider in ['Wikimedia Commons','Openverse','Geograph','National Library of Scotland']:
    if provider in sources:
        st.caption(provider+' : sélectionné — aucune clé requise.')
    else:
        st.caption(provider+' : désactivé.')
sources=[s for s in sources if not (s=='Pexels' and not pexels_key) and not (s=='Pixabay' and not pixabay_key)]
st.caption('Sources de recherche effectives : '+(', '.join(sources) or 'aucune'))
up=st.file_uploader('Importer un fichier Excel',type=['xlsx'])
if not up: st.stop()
data=up.getvalue()
wb=load_workbook(io.BytesIO(data),read_only=True,data_only=True)
sheet=st.selectbox('Feuille',wb.sheetnames)
column=st.text_input('Colonne des images','K').upper()
try:
    idx=column_index_from_string(column)-1
    rows=[]
    for i,r in enumerate(wb[sheet].values,1):
        if i==1 or len(r)<=idx or not r[idx]: continue
        s=str(r[idx])
        if re.search(r'aucune image',s,re.I): continue
        m=re.search(r'File:([^;—]+?\.(?:jpg|jpeg|png|tif))',s,re.I)
        q='File:'+m.group(1).strip() if m else re.split(r'—|;|\(lien\)',s)[0].strip()
        m2=re.search('«([^»]+)»',s)
        if not m and m2 and 'Recherche Commons' in s: q=m2.group(1)
        rows.append(dict(row=i,instruction=s,query=engine.normalize(q),include=True))
except Exception as e:
    st.error(str(e)); st.stop()
finally: wb.close()
if not rows: st.warning('Aucune ligne candidate'); st.stop()
key=hashlib.sha256(data+sheet.encode()+column.encode()+APP_VERSION.encode()+str(sources).encode()+hashlib.sha256((europeana_key+ai_key+pexels_key+pixabay_key+ai_model).encode()).digest()).hexdigest()
if st.session_state.get('filekey')!=key:
    st.session_state.update(filekey=key,results={},pack=None,records=[])
edited=st.data_editor(rows,disabled=['row','instruction'],key='edit'+key)
active=[r for r in edited if r['include'] and r['query'].strip()]
batch_size=st.selectbox('Nombre de lignes par recherche',[2,5,10],index=0)
if st.button('Réinitialiser les recherches'):
    st.session_state.results={}; st.session_state.pack=None
if st.button('Rechercher les prochaines lignes',disabled=not active or not sources):
    st.session_state.pack=None
    pending=[r for r in active if r['row'] not in st.session_state.results or st.session_state.results[r['row']].get('input_query')!=r['query']][:batch_size]
    progress=st.progress(0)
    for i,r in enumerate(pending):
        try:
            st.session_state.results[r['row']]=engine.discover(r['query'],sources,europeana_key,ai_key,pexels_key,pixabay_key,r['instruction'],ai_model)
            st.session_state.results[r['row']]['input_query']=r['query']
        except engine.RateLimited as e:
            st.warning(str(e)); break
        except Exception as e: st.error(f"Ligne {r['row']} : {e}")
        progress.progress((i+1)/len(pending))
    if not pending: st.info('Toutes les lignes sélectionnées ont déjà été recherchées.')
selections=[]
for r in active:
    n=r['row']
    if n not in st.session_state.results: continue
    result=st.session_state.results[n]
    if result.get('input_query')!=r['query']: continue
    candidates=result['images']
    with st.expander(f"Ligne {n} — {r['query']}"):
        if result.get('ai_queries'): st.caption('Requêtes IA : '+ ' / '.join(result['ai_queries']))
        st.caption('Recherches : '+ ' / '.join(result['queries']))
        for err in result.get('errors',[]): st.warning(err)
        for label,url in result.get('links',[]): st.markdown(f'[{label}]({url})')
        if result['excluded']:
            st.caption(f"{len(result['excluded'])} fichiers écartés (licence ou format).")
            for x in result['excluded'][:5]:
                st.markdown(f"[{x['title']}]({x['source']}) — {x['license'] or 'Licence inconnue'}")
        if not candidates:
            st.warning('Recherche incomplète : certaines sources ont échoué' if result.get('errors') else ('Aucun fichier trouvé pour ces mots-clés' if not result['excluded'] else 'Fichiers trouvés mais non admissibles au téléchargement'))
            st.caption('Modifiez la requête dans le tableau puis relancez la recherche.')
            continue
        indices=st.multiselect('Fichiers à retenir',list(range(len(candidates))),format_func=lambda i: candidates[i]['title']+' — '+candidates[i].get('provider',''),key=f'{key}-{n}-{hashlib.sha256(r["query"].encode()).hexdigest()}')
        selections.extend((n,candidates[i]) for i in indices)
        for a in candidates:
            st.markdown(f"[{a['title']}]({a['source']}) — {a.get('provider','')} — {a['license'] or a['license_url']} — {a['width']} × {a['height']}")
            st.caption(a['author']); st.write(a['description']); st.image(a['url'],width=220)
if st.button('Créer le ZIP',disabled=not selections):
    with st.spinner('Téléchargement...'):
        st.session_state.pack,st.session_state.records=engine.build_pack(selections)
if st.session_state.pack:
    records=st.session_state.records
    st.write(f"{sum(r['status']=='ok' for r in records)} images téléchargées sur {len(records)}")
    st.dataframe(records)
    st.download_button('Télécharger le ZIP',st.session_state.pack,'media-pack.zip','application/zip')
