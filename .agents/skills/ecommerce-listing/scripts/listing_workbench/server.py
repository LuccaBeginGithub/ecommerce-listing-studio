import argparse
import base64
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4
from zipfile import BadZipFile

from .agent import AgentExchange
from .catalog import PLATFORMS, currency_for, target_for, locales, scoped_drafts, targets_from_args, validate_targets
from .demo import TABLE as DEMO_TABLE, demo_output
from .engine import Codex, DEFAULT_SCENE_COUNT, EDITABLE, create_drafts, file_kind, format_copy, generate_images, scene_roles, validate_copy
from .batch import make_bundle, preview
from .exports import SELLER_FIELDS, VARIANT_FIELDS, copy_checks, effective_source, offered_images
from .media import assets, identity, ordered, text_image
from hashlib import sha256
from .supplier import IMAGE_TYPES, TABLE_TYPES, https_url, inside, parse_price, read_products

STATIC=Path(__file__).resolve().parent/'static'
ENTRYPOINT=STATIC.parent.parent/'workbench.py'
MAX_UPLOAD=48*1024*1024
MAX_FILE=16*1024*1024
SAMPLES=(
    'supplier_inputs/ABO_商品规格表.xlsx',
    'supplier_inputs/Livostyle_商品信息与SKU.xlsx',
    'supplier_inputs/Octaprice_product_capture.csv',
)

def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def read_json(path, default=None):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding='utf-8'))

def write_json(path, value):
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    temp.replace(path)

def text(value, label, limit, required=True):
    if not isinstance(value,str) or len(value)>limit or (required and not value.strip()):
        raise ValueError(f'{label} 无效，最多 {limit} 字符。')
    return value.strip()

def scene_count(value):
    if type(value) is not int or value<0:
        raise ValueError('场景图数量须为非负整数。')
    return value


def safe_name(name):
    name=text(name,'文件名',220)
    if Path(name).name!=name or name in ('.','..') or any(ord(char)<32 or char=='\\' for char in name):
        raise ValueError('文件名包含无效字符。')
    return name

def key():
    return uuid4().hex[:12]

def snapshot(item):
    return {k:deepcopy(item[k]) for k in ('revision','drafts','localized','overrides','media') if k in item}

def push_version(item,**changes):
    item['history'].append(snapshot(item))
    pending=next((c for c in item.get('comments',[]) if c['status']=='pending'),None)
    status=('images' if pending['kind']=='image' else 'revising') if pending else 'review'
    item.update(revision=item['revision']+1,approved=None,status=status,error='',**changes)

def localized_change(item,settings,language,platform,draft):
    updated={**scoped_drafts(item,settings,language),platform:draft}
    if language==locales(settings)[0]:
        return {'drafts':updated}
    return {'localized':{**item.get('localized',{}),language:updated}}


class Workbench:
    def __init__(self, project=None, engine=None):
        self.project=(project or Path.cwd()).resolve()
        self.state=self.project/'.listing-workbench'
        self.state.mkdir(exist_ok=True)
        self.runs=self.state/'runs'
        self.runs.mkdir(exist_ok=True)
        self.engine=engine or AgentExchange(self.project)
        self.mode='agent' if isinstance(self.engine,AgentExchange) else 'codex'
        self.lock=threading.RLock()
        self.pool=ThreadPoolExecutor(max_workers=2)
        self.events={}
        self.restore_interrupted()

    def restore_interrupted(self):
        for path in self.runs.glob('*/run.json'):
            run=read_json(path)
            jobs=[]
            changed=False
            for item in run['items']:
                pending=[c for c in item.get('comments',[]) if c['status']=='pending']
                jobs.extend((run['id'],item['key'],c['id']) for c in pending)
                if not pending and item['status'] in ('queued','generating','revising','images'):
                    item.update(status='error',error='工作台重启时任务尚未结束，可重试生成。')
                    changed=True
            if changed:
                write_json(path,run)
            for job in jobs:
                self.pool.submit(self.process_comment,*job)

    def path(self, rid):
        if not re.fullmatch('[a-f0-9]{12}',rid):
            raise KeyError('任务不存在。')
        return self.runs/rid/'run.json'

    def load(self,rid):
        run=read_json(self.path(rid))
        if run is None:
            raise KeyError('任务不存在。')
        return run

    def find_item(self,run,item_key):
        item=next((item for item in run['items'] if item['key']==item_key),None)
        if item is None:
            raise KeyError('商品不存在。')
        return item

    def update(self,rid,item_key,apply):
        with self.lock:
            run=self.load(rid)
            item=self.find_item(run,item_key)
            apply(item,run)
            run['updated_at']=now()
            write_json(self.path(rid),run)
            return deepcopy(item)

    def log(self,rid,item_key,label):
        event={'at':now(),'product_key':item_key,'label':label}
        with self.lock:
            buffer=self.events.setdefault(rid,deque(maxlen=80))
            buffer.append(event)
            with (self.path(rid).parent/'events.jsonl').open('a',encoding='utf-8') as file:
                file.write(json.dumps(event,ensure_ascii=False)+'\n')

    def event(self,rid,item_key):
        def update(kind, item_type):
            if kind in ('scene.planning','scene.generating'):
                self.log(rid,item_key,item_type)
            elif kind=='turn.started':
                self.log(rid,item_key,'Agent 开始处理')
            elif kind=='item.started' and item_type in ('web_search','image_generation'):
                self.log(rid,item_key,'Agent 正在核对来源或处理图像')
            elif kind=='turn.completed':
                self.log(rid,item_key,'Agent 已返回结果，正在校验')
            elif kind=='turn.failed':
                self.log(rid,item_key,'Agent 本次运行失败')
        return update

    def preferences(self):
        with self.lock:
            return read_json(self.state/'preferences.json',[])

    def scoped_rules(self,platform,language):
        return [{'field':r['field'],'rule':r['rule']} for r in self.preferences()
                if r['platform']==platform and r['language']==language][-20:]

    def import_files(self,directory,files):
        if not isinstance(files,list):
            raise ValueError('请上传文件列表。')
        stored=[]
        for file in files:
            if not isinstance(file,dict):
                raise ValueError('上传文件格式无效。')
            name=safe_name(file.get('name'))
            suffix=Path(name).suffix.lower()
            if suffix not in IMAGE_TYPES|TABLE_TYPES:
                raise ValueError(f'文件类型不支持：{name}')
            relative=text(file.get('relative_path',name),'文件相对路径',750)
            parts=relative.split('/')
            if parts[-1]!=name or any(safe_name(part)!=part for part in parts):
                raise ValueError(f'文件相对路径无效：{relative}')
            dest=directory.joinpath(*parts)
            if dest.exists():
                raise ValueError(f'存在重名文件：{relative}')
            try:
                data=base64.b64decode(file['data'],validate=True)
            except (TypeError,ValueError,KeyError) as exc:
                raise ValueError('上传的文件内容无法读取。') from exc
            if not data or len(data)>MAX_FILE:
                raise ValueError('每个文件需要大于 0 且不超过 16 MiB。')
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(data)
            if suffix in IMAGE_TYPES and not file_kind(dest):
                raise ValueError(f'图片文件无法识别：{name}')
            stored.append(dest)
        return stored

    def input_path(self,value):
        path=(self.project/text(value,'项目文件路径',750)).resolve()
        if not inside(path,self.project) or not path.is_file() or path.suffix.lower() not in TABLE_TYPES:
            raise ValueError('请选择项目目录内现有的 XLSX、CSV 或 TSV。')
        return path

    def create(self,payload):
        demo=payload.get('demo') is True
        targets=validate_targets(payload['targets']) if 'targets' in payload else targets_from_args(
            [],payload.get('platforms'),demo=demo)
        languages=payload.get('languages') or ([payload['language']] if payload.get('language') else [])
        if demo and not languages:
            languages=['en-US']
        if not isinstance(languages,list) or not languages or any(
            not isinstance(locale,str) or not re.fullmatch(r'[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*',locale)
            for locale in languages):
            raise ValueError('请确认输出语言（例如 en-US 或 es-US）。')
        requirements=payload.get('requirements')
        if requirements is None and demo:
            requirements=''
        languages=list(dict.fromkeys(languages))
        count=scene_count(payload.get('image_count',DEFAULT_SCENE_COUNT)) if payload.get('generate_images') is not False else 0
        settings={
            'image_count':count,
            'platforms':[target['platform'] for target in targets],'targets':targets,
            'language':languages[0],'languages':languages,'demo':demo,
            'requirements':text(requirements,'请确认本次要求，按常规做时可传空字符串',4000,False),
            'generate_images':count>0,
        }
        limit=payload.get('limit')
        rid=key()
        directory=self.runs/rid
        uploads=directory/'input'
        uploads.mkdir(parents=True)
        try:
            files=self.import_files(uploads,payload.get('files',[]))
            tables=[p for p in files if p.suffix.lower() in TABLE_TYPES]
            images=[p for p in files if p.suffix.lower() in IMAGE_TYPES]
            supplied=payload.get('path')
            if demo and (files or supplied):
                raise ValueError('演示使用随包样本，请单独提交自己的文件。')
            if not demo and len(tables)+(1 if supplied else 0)!=1:
                raise ValueError('每次导入一张商品表，可同时上传多张参考图。')
            path=DEMO_TABLE if demo else self.input_path(supplied) if supplied else tables[0]
            issues=[]
            products,total=read_products(path,self.project,images,limit,image_dir=uploads/'embedded',issues=issues)
        except Exception:
            shutil.rmtree(directory)
            raise
        items=[]
        for index, product in enumerate(products,1):
            items.append({
                'key':f'{index:03d}','source':product,'status':'queued','error':'',
                'drafts':{},'localized':{},'revision':0,'approved':None,'history':[],'pending_feedback':None,
                'thread':None,'overrides':{},'media':{'generated':[],'notes':[]},
            })
        run={'id':rid,'name':f'演示 · {path.name}' if demo else path.name,
             'created_at':datetime.now(timezone.utc).isoformat(timespec='microseconds'),'updated_at':now(),
             'source_count':total,'input_issues':issues,'settings':settings,'items':items}
        write_json(self.path(rid),run)
        self.log(rid,None,f'导入 {len(items)} 款，共 {total} 款可读商品')
        for item in items:
            self.pool.submit(self.generate,rid,item['key'])
        return rid

    def generate(self,rid,item_key):
        try:
            item=self.update(rid,item_key,lambda i,r:i.update(status='generating',error=''))
            settings=self.load(rid)['settings']
            self.log(rid,item_key,'生成所选平台的草稿')
            destination=self.path(rid).parent/'media'/item_key/key()
            prepared=demo_output(item['source'],settings) if settings.get('demo') else None
            localized={}
            thread=None
            for locale in locales(settings):
                rules={p:self.scoped_rules(p,locale) for p in settings['platforms']}
                if locale=='en-US' and prepared and not settings['requirements'] and not any(rules.values()):
                    localized[locale]=prepared
                else:
                    localized[locale],thread=create_drafts(
                        self.engine,item['source'],{**settings,'language':locale},rules,self.event(rid,item_key),scope=(rid,item_key))
            drafts=localized.pop(settings['language'])
            self.update(rid,item_key,lambda i,r:i.update(
                source=item['source'],drafts=drafts,localized=localized,thread=thread,revision=i['revision']+1,approved=None,pending_feedback=None,
            ))
            if settings['generate_images']:
                self.update(rid,item_key,lambda i,r:i.update(status='images'))
                self.log(rid,item_key,'根据原图规划商品场景图')
                destination.mkdir(parents=True,exist_ok=True)
                try:
                    assets=generate_images(self.engine,item['source'],destination,self.event(rid,item_key),
                                           roles=scene_roles(settings.get('image_count',DEFAULT_SCENE_COUNT)),
                                           feedback=settings['requirements'],
                                           preferences=self.scoped_rules('shared',settings['language']),scope=(rid,item_key))
                    self.update(rid,item_key,lambda i,r:i.update(media={
                        'generated':assets,'notes':['生成图需对照原图审核产品外观。']}))
                except (ValueError,OSError) as exc:
                    self.update(rid,item_key,lambda i,r:i['media']['notes'].append(str(exc)))
            self.update(rid,item_key,lambda i,r:i.update(status='review'))
            self.log(rid,item_key,'草稿可审核')
        except Exception as exc:
            self.update(rid,item_key,lambda i,r:i.update(status='error',error=str(exc)))
            self.log(rid,item_key,'处理失败，可重试')

    def save_preference(self,item,rid,comment):
        if not comment.get('remember'):
            return
        entry={'id':key(),'at':now(),'platform':comment['platform'],'field':comment['field'],
               'language':comment['language'],'rule':comment['feedback'],'source_run':rid,
               'source_product':item['source']['id']}
        rules=self.preferences()
        match=('platform','field','language','rule')
        if not any(all(old[k]==entry[k] for k in match) for old in rules):
            write_json(self.state/'preferences.json',rules+[entry])

    def ensure_version(self,item,payload):
        if not item['drafts'] or item['revision']!=payload.get('revision'):
            raise ValueError('版本已变化，请保留你的修改并重新打开当前版本。')

    def edit_action(self,rid,item_key,payload):
        platform=payload.get('platform')
        updates=payload.get('fields')
        if not isinstance(updates,dict) or not updates or any(field not in EDITABLE for field in updates):
            raise ValueError('请选择可编辑的字段。')
        def apply(item,run):
            self.ensure_version(item,payload)
            language=payload.get('language') or run['settings']['language']
            available=scoped_drafts(item,run['settings'],language)
            if platform not in available:
                raise ValueError('所选平台和语言还没有草稿。')
            next_copy={**available[platform],**updates}
            validate_copy(next_copy)
            if len(json.dumps(updates,ensure_ascii=False))>24_000:
                raise ValueError('修改内容超过 24000 字符。')
            push_version(item,**localized_change(item,run['settings'],language,platform,next_copy))
        self.update(rid,item_key,apply)

    def edit_seller_field(self,rid,item_key,payload):
        field=payload.get('field')
        variant=payload.get('variant')
        value=text(payload.get('value'),'字段值',5000,False)
        valid_fields=SELLER_FIELDS if variant is None else VARIANT_FIELDS
        if field not in (*valid_fields,'price') and not (field=='photo_urls' and variant is None):
            raise ValueError('该字段需要由系统计算或依据原始资料核对。')
        def apply(item,run):
            self.ensure_version(item,payload)
            platform=payload.get('platform')
            if platform not in run['settings']['platforms']:
                raise ValueError('平台不属于当前批次。')
            overrides=deepcopy(item.get('overrides',{}))
            if field=='photo_urls':
                links=[link.strip() for link in value.splitlines() if link.strip()]
                if any(not https_url(link) for link in links):
                    raise ValueError('图片链接须为 HTTPS，每行一条。')
                overrides['photo_urls']=list(dict.fromkeys(links))
            else:
                seller=overrides.setdefault('seller',{})
                if variant is None:
                    record=seller
                else:
                    if type(variant) is not int or not 0<=variant<len(item['source']['variants']):
                        raise ValueError('变体不存在。')
                    record=seller.setdefault('variants',{}).setdefault(str(variant),{})
                if field=='price':
                    currency=currency_for(target_for(run['settings'],platform)['site'])
                    price=parse_price(value)
                    if not currency or (value and price is None):
                        raise ValueError('请填写有效的零售价。')
                    prices=record.setdefault('prices',{})
                    if price is None:
                        prices.pop(currency,None)
                        if variant is None and currency=='USD':
                            overrides.pop('retail_usd',None)
                    else:
                        prices[currency]=price
                else:
                    if field=='quantity' and value and not re.fullmatch(r'[0-9]{1,10}',value):
                        raise ValueError('库存须为非负整数。')
                    if field=='condition' and value.casefold() not in ('','new','used','全新','二手'):
                        raise ValueError('请输入 New、Used、全新或二手。')
                    if field=='sku' and variant is not None and value:
                        source=effective_source(item)
                        if any(v.get('sku')==value for i,v in enumerate(source['variants']) if i!=variant):
                            raise ValueError('卖家 SKU 已用于同一商品的其他变体。')
                    fields=record.setdefault('fields',{})
                    if value:
                        fields[field]=value
                    else:
                        fields.pop(field,None)
            push_version(item,overrides=overrides)
        self.update(rid,item_key,apply)

    def field_note(self,rid,item_key,payload):
        label=text(payload.get('field'),'字段',100)
        feedback=text(payload.get('feedback'),'评论',2000)
        def apply(item,run):
            self.ensure_version(item,payload)
            platform=payload.get('platform')
            language=payload.get('language')
            if platform not in run['settings']['platforms'] or language not in locales(run['settings']):
                raise ValueError('平台或语言不属于当前批次。')
            item.setdefault('comments',[]).append({
                'id':key(),'kind':'field','status':'noted','platform':platform,'language':language,
                'field':label,'feedback':feedback,'at':now(),'base':item['revision'],
                'variant':payload.get('variant'),'asset':payload.get('asset'),
            })
        self.update(rid,item_key,apply)

    def revision_action(self,rid,item_key,payload):
        self.queue_comment(rid,item_key,payload,False)

    def image_action(self,rid,item_key,payload):
        self.queue_comment(rid,item_key,payload,True)

    def queue_comment(self,rid,item_key,payload,image):
        field=payload.get('role') if image else payload.get('field')
        platform='shared' if image else payload.get('platform')
        scene_set=image and field in ('both','scenes')
        single_scene=isinstance(field,str) and (field in ('hero','lifestyle') or re.fullmatch(r'scene-[1-9][0-9]*',field))
        if (image and not (scene_set or single_scene)) or (not image and (platform not in PLATFORMS or field not in EDITABLE)):
            raise ValueError('请选择所需平台及修改字段。')
        feedback=text(payload.get('feedback',''),'修改意见',2000,not image or bool(payload.get('image')))
        requested=scene_count(payload['count']) if scene_set and payload.get('count') is not None else None
        selection=text(payload.get('selection',''),'选中文字',500,False)
        region=payload.get('region')
        if region is not None and (not isinstance(region,list) or len(region)!=4
                or any(type(x) not in (int,float) or not 0<=x<=1 for x in region)
                or region[0]+region[2]>1.001 or region[1]+region[3]>1.001):
            raise ValueError('图片区域无效。')
        comment_id=key()
        def queue(item,run):
            self.ensure_version(item,payload)
            if any(c['status']=='pending' for c in item.get('comments',[])):
                raise ValueError('此商品还有一条评论正在处理。')
            language=payload.get('language') or run['settings']['language']
            if language not in locales(run['settings']):
                raise ValueError('请选择本批次配置的语言。')
            origin=None
            previous=None
            roles=None
            if image:
                origin=next((p for p in ordered(item) if p['id']==payload.get('image')),None)
                if origin is None and not payload.get('image') and not scene_set:
                    origin=next((p for p in ordered(item) if p.get('role')==field and not p.get('marketing')),None)
                if payload.get('image') and (not origin or not origin.get('path')):
                    raise ValueError('请选择可读取的本地图。')
                current_scenes=[p for p in ordered(item)
                                if p['kind']=='generated' and not p.get('marketing') and p.get('role','').startswith('scene-')]
                slots=[int(p['role'].split('-')[1]) for p in item['media']['generated']
                       if re.fullmatch(r'scene-[1-9][0-9]*',p.get('role',''))]
                next_slot=max(slots,default=0)+1
                if scene_set and requested is not None:
                    if requested<=len(current_scenes):
                        if requested<len(current_scenes):
                            media={**item['media'],'removed':[*item['media'].get('removed',[]),
                                   *(p['id'] for p in current_scenes[requested:])]}
                            push_version(item,media=media)
                        return
                    roles=scene_roles(requested-len(current_scenes),next_slot)
                elif scene_set:
                    roles=scene_roles(run['settings'].get('image_count') or DEFAULT_SCENE_COUNT,next_slot)
                elif origin and origin['group']=='generated' and not origin.get('marketing') and field.startswith('scene-'):
                    roles=(origin['role'],)
                else:
                    roles=scene_roles(1,next_slot)
                if not any(p.get('path') for p in item['source']['images']):
                    raise ValueError('需要本地原始参考图。')
            else:
                previous=scoped_drafts(item,run['settings'],language).get(platform)
                if not previous:
                    raise ValueError('所选平台尚无草稿。')
                if selection and (not isinstance(previous[field],str) or selection not in previous[field]):
                    raise ValueError('请在当前草稿中重新选择文字。')
            comment={'id':comment_id,'kind':'image' if image else 'copy','status':'pending',
                     'platform':platform,'field':field,'language':language,'feedback':feedback,
                     'selection':selection,'region':region,'origin':origin,'roles':roles,'base':item['revision'],
                     'previous':previous,'remember':payload.get('remember') is True,'at':now()}
            item.setdefault('comments',[]).append(comment)
            item.update(status='images' if image else 'revising',error='')
        item=self.update(rid,item_key,queue)
        if any(c['id']==comment_id for c in item.get('comments',[])):
            self.pool.submit(self.process_comment,rid,item_key,comment_id)

    def process_comment(self,rid,item_key,comment_id):
        run=self.load(rid)
        item=self.find_item(run,item_key)
        job=next(c for c in item['comments'] if c['id']==comment_id)
        platform,language,field=[job[k] for k in ('platform','language','field')]
        self.log(rid,item_key,'处理图片评论' if job['kind']=='image' else '处理文案评论')
        try:
            if job['kind']=='image':
                context=json.dumps({'region_xywh':job['region'],'instruction':job['feedback']},ensure_ascii=False)
                dest=self.path(rid).parent/'media'/item_key/key()
                dest.mkdir(parents=True,exist_ok=True)
                roles=job.get('roles') or (scene_roles(DEFAULT_SCENE_COUNT) if field in ('both','scenes') else scene_roles(1))
                result=generate_images(self.engine,item['source'],dest,self.event(rid,item_key),roles,context,
                                       [p for p in self.scoped_rules('shared',language) if p['field'] in (field,'both')],
                                       scope=(rid,item_key),selected=job['origin'],
                                       existing=[p['generation_prompt'] for p in ordered(item)
                                                 if p.get('generation_prompt') and p.get('role') not in roles])
            else:
                result,_=format_copy(self.engine,item['source'],{**run['settings'],'language':language},
                                     self.scoped_rules(platform,language),platform,self.event(rid,item_key),
                                     previous=job['previous'],feedback={'field':field,'instruction':job['feedback'],
                                     'selection':job['selection']},scope=(rid,item_key))
            def apply(current,batch):
                comment=next(c for c in current['comments'] if c['id']==comment_id)
                comment['result']=result
                if current['revision']!=job['base']:
                    comment['status']='suggested'
                    current.update(status='review',error='')
                else:
                    self.apply_comment(current,batch,comment,rid)
            self.update(rid,item_key,apply)
            self.log(rid,item_key,'评论已处理')
        except Exception as exc:
            def failed(current,batch):
                comment=next(c for c in current['comments'] if c['id']==comment_id)
                comment.update(status='failed',error=str(exc))
                current.update(status='review',error=str(exc))
            self.update(rid,item_key,failed)
            self.log(rid,item_key,'改稿失败，上一版本可继续使用')

    def apply_comment(self,item,run,comment,rid):
        if comment['kind']=='image':
            media={**item['media'],'generated':[*item['media']['generated'],*comment['result']]}
            origin=comment.get('origin')
            if origin and origin.get('group')=='generated' and not origin.get('marketing'):
                media['removed']=[*media.get('removed',[]),origin['id']]
                replacement=identity(comment['result'][0])
                media['order']=[replacement if photo['id']==origin['id'] else photo['id'] for photo in ordered(item)]
            push_version(item,media=media)
        else:
            platform,lang,field=[comment[k] for k in ('platform','language','field')]
            current=scoped_drafts(item,run['settings'],lang)[platform]
            push_version(item,**localized_change(item,run['settings'],lang,platform,{**current,field:comment['result'][field]}),
                         pending_feedback=comment)
        comment['status']='applied'
        item.update(status='review',error='')
        self.save_preference(item,rid,comment)

    def comment_action(self,rid,item_key,payload):
        action=payload.get('action')
        comment_id=payload.get('id')
        if action not in ('apply','dismiss','retry'):
            raise ValueError('请选择有效的评论操作。')
        def apply(item,run):
            self.ensure_version(item,payload)
            comment=next((c for c in item.get('comments',[]) if c['id']==comment_id),None)
            if not comment or comment['status']!=('failed' if action=='retry' else 'suggested'):
                raise ValueError('评论状态已变化。')
            if any(c['status']=='pending' for c in item['comments']):
                raise ValueError('请等待当前评论处理完成。')
            if action=='apply':
                self.apply_comment(item,run,comment,rid)
            elif action=='dismiss':
                comment['status']='dismissed'
            else:
                comment.update(status='pending',error='')
                item.update(status='revising',error='')
        self.update(rid,item_key,apply)
        if action=='retry':
            self.pool.submit(self.process_comment,rid,item_key,comment_id)

    def media_action(self,rid,item_key,payload):
        action=payload.get('action')
        if action not in ('primary','earlier','later','remove','review','caption'):
            raise ValueError('请选择有效的图片操作。')
        def apply(item,run):
            self.ensure_version(item,payload)
            photos=ordered(item)
            id_=payload.get('image')
            photo=next((p for p in photos if p['id']==id_),None)
            if not photo:
                raise ValueError('图片已移除或不存在。')
            media=deepcopy(item['media'])
            ids=[p['id'] for p in photos]
            index=ids.index(id_)
            if action=='remove':
                media['removed']=[*media.get('removed',[]),id_]
            elif action=='review':
                if photo['group']!='generated' or photo.get('marketing'):
                    raise ValueError('请选择需要对照原图检查的生成图。')
                media['generated'][photo['index']]['reviewed']=True
            elif action=='caption':
                language=payload.get('language') or run['settings']['language']
                if language not in locales(run['settings']):
                    raise ValueError('请选择本批次配置的语言。')
                if photo.get('marketing') or not photo.get('path'):
                    raise ValueError('请选择可读取的无字底图。')
                caption=text(payload.get('caption'),'已核实的图片文案',120)
                dest=self.path(rid).parent/'media'/item_key/(key()+'.png')
                dest.parent.mkdir(parents=True,exist_ok=True)
                digest=text_image(Path(photo['path']),dest,caption)
                media['generated'].append({'kind':'generated','role':photo.get('role','lifestyle'),
                    'path':str(dest),'sha256':digest,'language':language,'marketing':True,'caption':caption,
                    'base':id_,'references':[photo.get('sha256') or sha256(Path(photo['path']).read_bytes()).hexdigest()]})
            else:
                if photo.get('marketing'):
                    raise ValueError('营销版文字图保留在独立素材包。')
                to=max(0,index-1) if action=='earlier' else min(len(ids)-1,index+1) if action=='later' else 0
                ids.pop(index)
                ids.insert(to,id_)
                media['order']=ids
            push_version(item,media=media)
        self.update(rid,item_key,apply)

    def retry(self,rid,item_key):
        def queue(item,run):
            if item['status']!='error':
                raise ValueError('仅失败的任务可以重试。')
            if item['drafts']:
                item['history'].append(snapshot(item))
            item.update(status='queued',error='')
        self.update(rid,item_key,queue)
        self.pool.submit(self.generate,rid,item_key)

    def approve(self,rid,item_key,payload):
        remembered=text(payload.get('remember',''),'今后沿用的规则',500,False)
        def apply(item,run):
            if not item['drafts'] or item['revision']!=payload.get('revision') or item['status'] not in ('review','approved'):
                raise ValueError('请刷新页面并确认当前版本。')
            if remembered:
                feedback=item.get('pending_feedback')
                if not feedback:
                    raise ValueError('只有已完成的改稿可保存为偏好。')
                entry={'id':key(),'at':now(),'platform':feedback['platform'],'field':feedback['field'],
                       'language':feedback.get('language',run['settings']['language']),'rule':remembered,'source_run':rid,
                       'source_product':item['source']['id']}
                preferences=self.preferences()
                match=('platform','field','language','rule')
                if not any(all(old[k]==entry[k] for k in match) for old in preferences):
                    write_json(self.state/'preferences.json',preferences+[entry])
            item.update(status='approved',approved=item['revision'])
        self.update(rid,item_key,apply)
        self.log(rid,item_key,'当前版本已确认')

    def approve_batch(self,rid,payload):
        expected=payload.get('revisions')
        if not isinstance(expected,dict) or not expected or any(type(v) is not int for v in expected.values()):
            raise ValueError('没有可确认的待审批商品。')
        with self.lock:
            run=self.load(rid)
            items=[self.find_item(run,item_key) for item_key in expected]
            if any(item['status']!='review' or item['revision']!=expected[item['key']] or not item['drafts']
                   for item in items):
                raise ValueError('部分商品版本已变化，请刷新后重新确认。')
            for item in items:
                item.update(status='approved',approved=item['revision'])
            run['updated_at']=now()
            write_json(self.path(rid),run)
        self.log(rid,None,f'已确认 {len(items)} 款商品')
        return len(items)

    def restore(self,rid,item_key,payload):
        def apply(item,run):
            if item['status'] not in ('review','approved') or item['revision']!=payload.get('revision'):
                raise ValueError('请刷新页面并选择当前版本。')
            if not item['history']:
                raise ValueError('没有上一版。')
            prior=item['history'].pop()
            item['history'].append(snapshot(item))
            restored={k:prior[k] for k in ('drafts','localized','overrides','media') if k in prior}
            item.update(**restored,revision=item['revision']+1,approved=None,pending_feedback=None,status='review',error='')
        self.update(rid,item_key,apply)

    def confirm_facts(self,rid,item_key,payload):
        cost=text(payload.get('retail_usd',''),'已确认的 USD 零售价',30,False)
        price=parse_price(cost)
        condition=payload.get('condition','')
        if (cost and price is None) or condition not in ('','New','Used'):
            raise ValueError('请输入有效的 USD 金额和明确的成色。')
        photo_urls=text(payload.get('photo_urls',''),'已确认的图片链接',5000,False).splitlines()
        photo_urls=[url.strip() for url in photo_urls if url.strip()]
        if len(photo_urls)>12 or any(not https_url(url) for url in photo_urls):
            raise ValueError('最多 12 条 HTTPS 图片链接。')
        def apply(item,run):
            if item['status'] not in ('review','approved') or item['revision']!=payload.get('revision'):
                raise ValueError('请刷新页面并使用当前版本。')
            overrides=deepcopy(item.get('overrides',{}))
            seller=overrides.get('seller',{})
            seller.get('prices',{}).pop('USD',None)
            seller.get('fields',{}).pop('condition',None)
            push_version(item,overrides={**overrides,'retail_usd':price,'condition':condition,'photo_urls':photo_urls})
        self.update(rid,item_key,apply)
        self.log(rid,item_key,'保存人工确认的上品字段，等待审核')

    def clear_preference(self,rule_id):
        with self.lock:
            prefs=self.preferences()
            write_json(self.state/'preferences.json',[r for r in prefs if r['id']!=rule_id])

    def list_runs(self):
        rows=[]
        with self.lock:
            for file in self.runs.glob('*/run.json'):
                run=read_json(file)
                rows.append({k:run[k] for k in ('id','name','created_at','updated_at')})
        return sorted(rows,key=lambda r:r['updated_at'],reverse=True)

    def view(self,rid):
        with self.lock:
            run=self.load(rid)
            log=self.events.get(rid)
            if log is None:
                file=self.path(rid).parent/'events.jsonl'
                log=deque(maxlen=30)
                if file.is_file():
                    with file.open(encoding='utf-8') as events:
                        for line in events:
                            log.append(json.loads(line))
            run['events']=list(log)[-20:]
        settings=run['settings']
        run['platform_labels']={p:PLATFORMS[p].name for p in settings['platforms']}
        run['currencies']={p:currency_for(target_for(settings,p)['site']) for p in settings['platforms']}
        for item in run['items']:
            seller=effective_source(item)
            item['seller']={field:seller.get(field,'') for field in (*SELLER_FIELDS,'retail_usd','prices')}
            item['seller']['variants']=[{field:v.get(field,'') for field in (*VARIANT_FIELDS,'retail_usd','prices')}
                                        for v in seller['variants']]
            item['seller']['photo_urls']=[p['url'] for p in offered_images(item) if https_url(p.get('url',''))]
            item['checks']={p:copy_checks(item,p) for p in item['drafts']}
            for comment in item.get('comments',[]):
                if comment.get('origin') and comment['origin'].get('path'):
                    comment['origin'].pop('path')
                if comment['kind']=='image' and isinstance(comment.get('result'),list):
                    for image in comment['result']:
                        photo_id=identity(image)
                        image.pop('path',None)
                        image['preview']=f'/api/media/{rid}/{item["key"]}/asset/{photo_id}'
            item['visible_images']=[p['id'] for p in ordered(item)]
            item['history_count']=len(item.pop('history'))
            item.pop('thread')
            for group,images in [('source',item['source']['images']),('generated',item['media']['generated'])]:
                for index,image in enumerate(images):
                    photo_id=identity(image)
                    image['id']=photo_id
                    if 'path' in image:
                        image['preview']=f'/api/media/{rid}/{item["key"]}/asset/{photo_id}'
                        image.pop('path')
                    elif image.get('url'):
                        image['preview']=image['url']
        return run

    def media_file(self,rid,item_key,group,index):
        run=self.load(rid)
        item=self.find_item(run,item_key)
        if group=='asset':
            candidates=assets(item)+[p for c in item.get('comments',[]) if c['kind']=='image'
                                     for p in c.get('result',[])]
            photo=next((p for p in candidates if identity(p)==index),{})
        else:
            images=item['source']['images'] if group=='source' else item['media']['generated']
            offset=int(index)
            photo=images[offset] if 0<=offset<len(images) else {}
        if not photo.get('path'):
            raise KeyError('图片不存在。')
        path=Path(photo['path'])
        if not inside(path,self.project) or not path.is_file() or not file_kind(path):
            raise KeyError('图片不存在。')
        return path

    def export(self,rid,payload):
        with self.lock:
            run=self.load(rid)
        encoded=payload.get('template') or payload.get('ebay_template')
        template=base64.b64decode(encoded,validate=True) if encoded else None
        if template and len(template)>4*1024*1024:
            raise ValueError('模板须小于 4 MiB。')
        bindings=payload.get('bindings')
        if bindings is not None and not isinstance(bindings,dict):
            raise ValueError('字段映射需要是 JSON 对象。')
        return make_bundle(run,template,platform=payload.get('platform'),locale=payload.get('language'),
                           marketing=payload.get('marketing') is True,template_name=payload.get('template_name',''),
                           bindings=bindings)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def local(self):
        return self.headers.get('Host','') in {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}

    def respond(self,status,body,content='application/json; charset=utf-8',filename=None):
        self.send_response(status)
        self.send_header('Content-Type',content)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Frame-Options','DENY')
        if filename:
            self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def json(self,data,status=200):
        self.respond(status,json.dumps(data,ensure_ascii=False).encode())

    def parse(self):
        length=int(self.headers.get('Content-Length','0'))
        if not 0<length<=MAX_UPLOAD or self.headers.get_content_type()!='application/json':
            raise ValueError('请求需要 JSON，且上传总大小须小于 48 MiB。')
        raw=json.loads(self.rfile.read(length))
        if not isinstance(raw,dict):
            raise ValueError('请求格式无效。')
        return raw

    def dispatch(self,write):
        if not self.local():
            self.json({'error':'仅允许本机访问。'},403)
            return
        if write and (
            self.headers.get('X-Listing-Workbench')!='1' or
            self.headers.get('Origin') not in (None,f'http://{self.headers.get("Host")}')
        ):
            self.json({'error':'请在本地工作台发起操作。'},403)
            return
        p=urlsplit(self.path).path
        app=self.server.workbench
        try:
            if not write and p in ('/','/app.js','/style.css'):
                file=STATIC/('index.html' if p=='/' else p[1:])
                self.respond(200,file.read_bytes(),(mimetypes.guess_type(file.name)[0] or 'text/plain')+'; charset=utf-8')
            elif not write and p=='/api/runs':
                self.json({'runs':app.list_runs(),'samples':[v for v in SAMPLES if (app.project/v).is_file()]})
            elif not write and p=='/api/workspace':
                self.json({'workspace':str(app.project),'engine':app.mode})
            elif write and p=='/api/runs':
                self.json({'id':app.create(self.parse())},201)
            elif not write and p=='/api/preferences':
                self.json({'preferences':app.preferences()})
            elif write and p=='/api/preferences/remove':
                app.clear_preference(self.parse().get('id'))
                self.json({'ok':True})
            elif not write and p.startswith('/api/media/'):
                _,_,_,rid,product,group,index=p.split('/')
                if group not in ('source','generated','asset'):
                    raise ValueError('图片路径无效。')
                file=app.media_file(rid, product,group,index)
                self.respond(200,file.read_bytes(),mimetypes.guess_type(file.name)[0] or 'application/octet-stream')
            elif p.startswith('/api/runs/'):
                parts=p.removeprefix('/api/runs/').split('/')
                rid=parts[0]
                if not write and len(parts)==1:
                    self.json(app.view(rid))
                elif not write and len(parts)==2 and parts[1]=='results':
                    run=app.load(rid)
                    settings=run['settings']
                    search=parse_qs(urlsplit(self.path).query)
                    platform=search.get('platform',settings['platforms'])[0]
                    language=search.get('language',locales(settings))[0]
                    self.json(preview(run,platform,language)[0])
                elif len(parts)>=2 and parts[1]=='requests':
                    if app.mode!='agent':
                        raise ValueError('此工作台使用自动执行适配器。')
                    if self.headers.get('X-Listing-Workbench')!='1':
                        raise ValueError('请通过工作台命令读取 Agent 请求。')
                    app.load(rid)
                    if not write and len(parts)==2:
                        self.json({'requests':app.engine.requests(rid)})
                    elif write and len(parts)==3:
                        app.engine.respond(rid,parts[2],self.parse())
                        self.json({'ok':True})
                    else:
                        raise KeyError('路由不存在。')
                elif write and len(parts)==2 and parts[1]=='approve':
                    self.json({'approved':app.approve_batch(rid,self.parse())})
                elif write and len(parts)==2 and parts[1]=='export':
                    self.respond(200,app.export(rid,self.parse()),'application/zip',f'listing-{rid}.zip')
                elif write and len(parts)==3:
                    item,action=parts[1:]
                    data=self.parse()
                    operations={'revise':app.revision_action,'approve':app.approve,'restore':app.restore,'facts':app.confirm_facts,'images':app.image_action,'edit':app.edit_action,'seller-field':app.edit_seller_field,'note':app.field_note,'media':app.media_action,'comment':app.comment_action}
                    if action=='retry':
                        app.retry(rid,item)
                    elif action in operations:
                        operations[action](rid,item,data)
                    else:
                        raise KeyError('此操作不存在。')
                    self.json({'ok':True})
                else:
                    raise KeyError('路由不存在。')
            else:
                raise KeyError('路由不存在。')
        except KeyError as exc:
            self.json({'error':str(exc).strip("'")},404)
        except (ValueError,OSError,TypeError,BadZipFile) as exc:
            self.json({'error':str(exc)},400)

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)

def serve(port,app=None,*,workspace=None,mode='agent'):
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    project=workspace or Path.cwd()
    server.workbench=app or Workbench(project=project,engine=Codex(project) if mode=='codex' else None)
    print(f'Listing Workbench http://127.0.0.1:{server.server_port}',flush=True)
    server.serve_forever()

def request(port,path,data=None,*,binary=False,timeout=4):
    url=f'http://127.0.0.1:{port}{path}'
    serialized=json.dumps(data,ensure_ascii=False).encode() if data is not None else None
    if serialized is not None and len(serialized)>MAX_UPLOAD:
        raise ValueError('上传请求超过 48 MiB。请减少附件大小或数量。')
    req=Request(url,data=serialized,headers={'Content-Type':'application/json','X-Listing-Workbench':'1'})
    with urlopen(req,timeout=timeout) as response:
        return response.read() if binary else json.load(response)

def check_workspace(port,workspace,mode=None):
    conflict=f'端口 {port} 已供其他本地服务或工作区使用，请统一改用另一个 --port。'
    try:
        service=request(port,'/api/workspace')
    except (HTTPError,ValueError) as exc:
        raise ValueError(conflict) from exc
    if not isinstance(service,dict) or service.get('workspace')!=str(workspace):
        raise ValueError(conflict)
    if mode is not None and service.get('engine')!=mode:
        raise ValueError(f'此工作区的工作台已使用 {service.get("engine","旧版")} 模式。切换前请结束已有任务并重启服务。')

def start_background(port,workspace,mode):
    try:
        check_workspace(port,workspace,mode)
    except URLError:
        state=workspace/'.listing-workbench'
        state.mkdir(exist_ok=True)
        with (state/'server.log').open('a',encoding='utf-8') as log:
            subprocess.Popen([sys.executable,str(ENTRYPOINT),'--workspace',str(workspace),'--port',str(port),'--engine',mode],
                             cwd=workspace,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
        for _ in range(40):
            time.sleep(.15)
            try:
                check_workspace(port,workspace,mode)
                break
            except URLError:
                continue
        else:
            raise ValueError(f'工作台启动失败，请查看 {state}/server.log')
    print(f'http://127.0.0.1:{port}/')

def respond_to_request(args):
    path=args.workspace/Path(args.respond).expanduser()
    with path.open('rb') as file:
        content=file.read(1024*1024+1)
    if len(content)>1024*1024:
        raise ValueError('Agent 回复 JSON 不能超过 1 MiB。')
    reply=json.loads(content)
    if not isinstance(reply,dict) or not re.fullmatch('[a-f0-9]{32}',args.request):
        raise ValueError('请提供有效的请求 ID 和 JSON 对象。')
    request(args.port,run_path(args.run)+'/requests/'+args.request,reply)
    print(json.dumps({'ok':True,'request':args.request}))

def encode_attachment(path,max_bytes=MAX_FILE):
    with path.open('rb') as file:
        contents=file.read(max_bytes+1)
    if not 0<len(contents)<=max_bytes:
        raise ValueError(f'文件需要大于 0 且不超过 {max_bytes//(1024*1024)} MiB：{path.name}')
    return base64.b64encode(contents).decode('ascii')

def submission(args):
    project=args.workspace
    languages=args.language or (['en-US'] if args.demo else [])
    if not languages or (args.requirements is None and not args.demo):
        raise ValueError('请先确认输出语言和要求，按常规做时使用 --requirements ""。')
    targets=targets_from_args(args.target,args.platform,demo=args.demo)
    data={'languages':languages,'targets':targets,'limit':args.limit,'requirements':args.requirements or '',
          'generate_images':not args.no_images,'image_count':args.image_count if args.image_count is not None else DEFAULT_SCENE_COUNT,'demo':args.demo}
    if args.demo:
        return data
    supplied=Path(args.submit).expanduser()
    table=(project/supplied).resolve()
    if table.suffix.lower() not in TABLE_TYPES or not table.is_file():
        raise ValueError('请选择现有的 XLSX、CSV 或 TSV 文件。')
    files={}
    payload_bytes=0
    def attach(path,relative):
        nonlocal payload_bytes
        previous=files.get(relative)
        if previous:
            if previous[0]!=path:
                raise ValueError(f'附件的目标路径重复：{relative}')
            return
        size=path.stat().st_size
        if not 0<size<=MAX_FILE:
            raise ValueError(f'文件需要大于 0 且不超过 16 MiB：{path.name}')
        payload_bytes+=4*((size+2)//3)
        if payload_bytes>MAX_UPLOAD:
            raise ValueError('上传请求超过 48 MiB。请减少附件大小或数量。')
        entry={'name':Path(relative).name,'data':encode_attachment(path)}
        if relative!=entry['name']:
            entry['relative_path']=relative
        files[relative]=(path,entry)

    if inside(table,project):
        data['path']=table.relative_to(project).as_posix()
    elif supplied.is_absolute():
        attach(table,table.name)
        # Copy only images named by selected rows and contained in the table's own folder.
        products,_=read_products(table,table.parent,count=args.limit)
        for product in products:
            for image in product['images']:
                if path:=image.get('path'):
                    local=Path(path)
                    if inside(local,table.parent):
                        attach(local,local.relative_to(table.parent).as_posix())
    else:
        raise ValueError('工作区以外的商品表需要使用绝对路径。')
    for attachment in args.attachment:
        supplied_image=Path(attachment).expanduser()
        image=(project/supplied_image).resolve()
        if supplied_image.suffix.lower() not in IMAGE_TYPES or not image.is_file():
            raise ValueError(f'请选择支持的参考图文件：{attachment}')
        # Keep a relative reference already selected from an external table as-is.
        if not any(existing==image for existing,_ in files.values()):
            attach(image,supplied_image.name)
    if files:
        data['files']=[entry for _,entry in files.values()]
    return data

def run_path(rid):
    if not re.fullmatch('[a-f0-9]{12}',rid):
        raise ValueError('任务 ID 应为链接中 run= 后面的 12 个字符。')
    return f'/api/runs/{rid}'

def run_url(port,rid):
    return f'http://127.0.0.1:{port}/#run={rid}'

def item_in_run(run,item_key):
    item=next((item for item in run['items'] if item['key']==item_key),None)
    if item is None:
        raise ValueError('该任务没有这个商品。请使用状态输出中的商品 key。')
    return item

def show_status(args):
    run=request(args.port,run_path(args.status),timeout=30)
    items=run['items']
    count=len(items)
    report={key:run[key] for key in ('id','name','created_at','updated_at','source_count','settings')}
    report.update(url=run_url(args.port,run['id']),selected_count=count,
                  not_selected_count=run['source_count']-count,
                  status_counts=dict(Counter(item['status'] for item in items)))
    report['items']=[{
        'key':item['key'],'source_id':item['source']['id'],'name':item['source']['name'],
        **{key:item[key] for key in ('status','revision','approved','error')},
    } for item in items]
    steps={}
    for platform in run['settings']['platforms']:
        for language in locales(run['settings']):
            parsed=request(args.port,f"{run_path(args.status)}/results?platform={platform}&language={language}",timeout=30)
            for issue in parsed['issue_groups']:
                if issue['text'] in ('尚无草稿。','使用上一已保存版本。') or (issue['level']!='block' and
                        not issue['text'].startswith(('需要','对照','接口待补'))):
                    continue
                summary=steps.setdefault(issue['text'],{'message':issue['text'],'platforms':[], 'products':[]})
                if platform not in summary['platforms']:
                    summary['platforms'].append(platform)
                summary['products']=list(dict.fromkeys([*summary['products'],*issue['products']]))
    report['next_steps']=list(steps.values())
    if args.item:
        report['item']=item_in_run(run,args.item)
    print(json.dumps(report,ensure_ascii=False,indent=2))

def change_item(args,action):
    path=run_path(args.run)
    item=item_in_run(request(args.port,path,timeout=30),args.item)
    revision=item['revision']
    if args.revision is not None and args.revision!=revision:
        raise ValueError(f'商品当前版本为 {revision}。请查看当前版本后再操作。')
    payload={'revision':revision}
    if action=='revise':
        payload.update(platform=args.platform[0],field=args.field,feedback=args.revise,language=(args.language or [None])[0])
    elif action=='approve':
        payload['remember']=args.remember or ''
    elif action=='images':
        payload.update(role=args.images,feedback=args.feedback or '',count=args.image_count)
    elif action=='facts':
        previous=item['overrides']
        payload.update(
            retail_usd=args.price if args.price is not None else previous.get('retail_usd') or '',
            condition=args.condition if args.condition is not None else previous.get('condition',''),
            photo_urls='\n'.join(args.photo_url if args.photo_url is not None else previous.get('photo_urls',[])),
        )
    request(args.port,f'{path}/{item["key"]}/{action}',payload,timeout=30)
    print(json.dumps({'ok':True,'action':action,'run':args.run,'item':item['key'],'revision':revision,
                      'url':run_url(args.port,args.run)},ensure_ascii=False))

def save_export(args):
    path=run_path(args.run)
    destination=args.workspace/Path(args.export).expanduser()
    if destination.exists() or destination.is_symlink():
        raise ValueError(f'导出文件已存在：{destination}')
    template=None
    if args.ebay_template:
        template=encode_attachment(args.workspace/Path(args.ebay_template).expanduser(),1024*1024)
    template_name=''
    bindings=None
    if args.template:
        file=args.workspace/Path(args.template).expanduser()
        template=encode_attachment(file,4*1024*1024)
        template_name=file.name
    if args.bindings:
        bindings=read_json(args.workspace/Path(args.bindings).expanduser())
        if not isinstance(bindings,dict):
            raise ValueError('请选择字段映射对象的 JSON 文件。')
    data=request(args.port,path+'/export',{'template':template,'template_name':template_name,'bindings':bindings,
                 'platform':(args.platform or [None])[0],'language':(args.language or [None])[0],
                 'marketing':args.marketing},binary=True,timeout=120)
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent,delete=False) as file:
        temporary=Path(file.name)
        try:
            file.write(data)
            file.close()
            os.link(temporary,destination)
        finally:
            temporary.unlink()
    print(destination.resolve())

def main(argv=None):
    parser=argparse.ArgumentParser(description='本地 AI 上品工作台')
    parser.add_argument('--workspace',type=Path,default=Path.cwd(),metavar='DIR',
                        help='商品表和任务状态所在的项目目录，默认使用当前目录')
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--engine',choices=('agent','codex'),default='agent',
                        help='启动模式，默认由调用 Skill 的 Agent 返回结果')
    parser.add_argument('--background',action='store_true')
    command=parser.add_mutually_exclusive_group()
    command.add_argument('--submit',metavar='TABLE',help='提交一张商品表')
    command.add_argument('--demo',action='store_true',help='使用随包的 ABO 演示样本')
    command.add_argument('--status',metavar='RUN_ID',help='查看任务状态，搭配 --item 查看商品草稿')
    command.add_argument('--requests',metavar='RUN_ID',help='读取当前任务中等待 Agent 处理的请求')
    command.add_argument('--respond',metavar='JSON_FILE',help='向工作台提交指定 Agent 请求的 JSON 回复')
    command.add_argument('--revise',metavar='TEXT',help='修改一个平台字段')
    command.add_argument('--approve',action='store_true',help='确认当前草稿版本')
    command.add_argument('--retry',action='store_true',help='重试处理失败的商品')
    command.add_argument('--restore',action='store_true',help='恢复上一份草稿内容')
    command.add_argument('--images',metavar='ROLE',help='生成场景图，使用 scenes 或场景编号 scene-N')
    command.add_argument('--facts',action='store_true',help='录入已人工核实的商品信息')
    command.add_argument('--preferences',action='store_true',help='查看工作区偏好')
    command.add_argument('--forget',metavar='PREFERENCE_ID',help='撤销指定偏好')
    command.add_argument('--export',metavar='ZIP',help='导出本批已确认的商品')
    parser.add_argument('--run',metavar='RUN_ID')
    parser.add_argument('--request',metavar='REQUEST_ID')
    parser.add_argument('--item',metavar='ITEM_KEY')
    parser.add_argument('--revision',type=int,help='要求当前版本与此版本一致')
    parser.add_argument('--language',action='append',help='输出语言，可重复指定')
    parser.add_argument('--target',action='append',metavar='PLATFORM=SITE[:MODE]')
    parser.add_argument('--platform',action='append',choices=PLATFORMS)
    parser.add_argument('--field',choices=EDITABLE)
    parser.add_argument('--limit',type=int,help='指定处理源表前 N 款，省略则处理全部')
    parser.add_argument('--requirements',help='已确认的要求，按常规做时传空字符串')
    parser.add_argument('--attachment',action='append',default=[],metavar='IMAGE',help='添加可读的本地参考图，可重复指定')
    image_options=parser.add_mutually_exclusive_group()
    image_options.add_argument('--generate-images',action='store_true',help='生成三张定制场景图（默认）')
    image_options.add_argument('--no-images',action='store_true',help='仅使用提供的原图')
    parser.add_argument('--image-count',type=int,help='每款场景图总数，默认 3；使用 0 表示仅保留原图')
    parser.add_argument('--feedback',help='图片修改意见')
    parser.add_argument('--remember',help='确认改稿时保存明确要求长期沿用的偏好')
    parser.add_argument('--price',metavar='USD')
    parser.add_argument('--condition',choices=('New','Used',''))
    parser.add_argument('--photo-url',action='append',metavar='HTTPS_URL')
    parser.add_argument('--ebay-template',metavar='CSV')
    parser.add_argument('--template',metavar='FILE')
    parser.add_argument('--bindings',metavar='JSON_FILE')
    parser.add_argument('--marketing',action='store_true')
    args=parser.parse_args(argv)
    controls={'revise':args.revise is not None,'approve':args.approve,'retry':args.retry,
              'restore':args.restore,'images':args.images is not None,'facts':args.facts}
    action=next((name for name,enabled in controls.items() if enabled),None)
    if action and not (args.run and args.item):
        parser.error('商品操作需要 --run RUN_ID 和 --item ITEM_KEY。')
    if args.export and not args.run:
        parser.error('--export 需要 --run RUN_ID。')
    if args.respond and not (args.run and args.request):
        parser.error('--respond 需要 --run RUN_ID 和 --request REQUEST_ID。')
    if args.request and not args.respond:
        parser.error('--request 仅用于 --respond。')
    if args.revise is not None and (not args.revise.strip() or len(args.platform or [])!=1 or not args.field):
        parser.error('--revise 需要修改意见、一个 --platform 和一个 --field。')
    fact_options=(args.price,args.condition,args.photo_url)
    if args.facts and all(value is None for value in fact_options):
        parser.error('--facts 需要至少一个 --price、--condition 或 --photo-url。')
    if (args.run and not (action or args.export or args.respond) or args.item and not (action or args.status) or
        args.revision is not None and not action or args.field and action!='revise' or
        args.remember is not None and action!='approve' or args.feedback is not None and action!='images' or
        any(value is not None for value in fact_options) and not args.facts or
        (args.ebay_template or args.template or args.bindings or args.marketing) and not args.export or
        args.ebay_template and args.template or args.bindings and not args.template or
        (args.attachment or args.limit is not None or args.generate_images or args.no_images or args.requirements is not None or
         args.target) and not (args.submit or args.demo) or
        args.language and not (args.submit or args.demo or action=='revise' or args.export) or
        args.platform and not (args.submit or args.demo or action=='revise' or args.export)):
        parser.error('请将选项与对应的操作一起使用。')
    if args.image_count is not None and (args.image_count<0 or args.no_images or not (
            args.submit or args.demo or args.images in ('scenes','both'))):
        parser.error('--image-count 需为非负整数，可用于提交、演示或 --images scenes。')
    if args.limit is not None and args.limit<1:
        parser.error('商品数量必须为正整数。')
    args.workspace=args.workspace.expanduser().resolve()
    if not args.workspace.is_dir():
        parser.error('请选择已存在的工作区目录。')
    try:
        if args.background:
            start_background(args.port,args.workspace,args.engine)
        elif args.submit or args.demo or args.status or args.requests or args.respond or action or args.export or args.preferences or args.forget:
            check_workspace(args.port,args.workspace)
        if args.submit or args.demo:
            data=submission(args)
            result=request(args.port,'/api/runs',data,timeout=120)
            rid=result['id']
            print(run_url(args.port,rid))
            try:
                run=request(args.port,run_path(rid),timeout=30)
                selected,total=len(run['items']),run['source_count']
                print(f'已提交 {selected}/{total} 款商品。未选择 {total-selected} 款。',file=sys.stderr)
            except (URLError,TimeoutError,ValueError,KeyError) as exc:
                print(f'任务已提交，暂未读取商品数量。可用 --status {rid} 查询。{exc}',file=sys.stderr)
        elif args.status:
            show_status(args)
        elif args.requests:
            pending=request(args.port,run_path(args.requests)+'/requests')
            print(json.dumps(pending,ensure_ascii=False,indent=2))
        elif args.respond:
            respond_to_request(args)
        elif action:
            change_item(args,action)
        elif args.export:
            save_export(args)
        elif args.preferences:
            print(json.dumps(request(args.port,'/api/preferences'),ensure_ascii=False,indent=2))
        elif args.forget:
            print(json.dumps(request(args.port,'/api/preferences/remove',{'id':args.forget}),ensure_ascii=False))
        elif not args.background:
            serve(args.port,workspace=args.workspace,mode=args.engine)
    except HTTPError as exc:
        try:
            message=json.load(exc).get('error',str(exc))
        except (ValueError,AttributeError):
            message=str(exc)
        sys.exit(message)
    except TimeoutError:
        sys.exit('请求超时。提交或修改的结果可能仍在处理，请查看任务状态后再决定是否重试。')
    except URLError as exc:
        if isinstance(exc.reason,TimeoutError):
            sys.exit('请求超时。提交或修改的结果可能仍在处理，请查看任务状态后再决定是否重试。')
        sys.exit('无法连接本地工作台。可用 --background 启动。')
    except (OSError,ValueError,BadZipFile) as exc:
        sys.exit(str(exc))

if __name__=='__main__':
    main()
