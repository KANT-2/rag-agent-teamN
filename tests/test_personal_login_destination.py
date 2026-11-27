from urllib.parse import parse_qs,urlsplit
import pytest
from app.api.auth import post_login_destination
ID='a'*64


def test_personal_key_return_and_original_record_are_normalized():
    record=f'/records?id={ID}&tab=reproduction'
    assert post_login_destination(record)==record
    destination=post_login_destination('/settings?section=openai&return_to='+record.replace('?','%3F').replace('&','%26').replace('=','%3D'))
    assert urlsplit(destination).path=='/settings'
    assert parse_qs(urlsplit(destination).query)=={'section':['openai'],'return_to':[record]}
    assert post_login_destination(record+'&purpose=submission&return_record='+ID)==record+'&purpose=submission&return_record='+ID
    assert post_login_destination('/settings?section=openai')=='/settings?section=openai'
    assert post_login_destination('/api/auth/cli/approve?code=ABC123EF')=='/api/auth/cli/approve?code=ABC123EF'


@pytest.mark.parametrize('value',[
    '/records?id='+ID+'&purpose=admin','/records?id='+ID+'&return_record='+ID,
    '/records?id='+ID+'&purpose=submission&return_record=bad',
    'https://outside.test/records?id='+ID,'//outside.test/records?id='+ID,
    '/%2Foutside.test','%2Fsettings%3Fsection%3Dopenai','/settings?section=openai#external',
    '/settings?section=openai&return_to=https%3A%2F%2Foutside.test',
    '/settings?section=openai&return_to=%252Frecords%253Fid%253D'+ID,
    '/settings?section=openai&return_to=%2F%2Foutside.test',
    '/settings?section=openai&key=secret','/settings?section=openai&section=openai',
    '/records?id='+ID+'&tab=reproduction&token=secret','/records?id=bad',
    '/records?id='+ID+'&tab=unknown','/records?id='+ID+'&id='+ID,
    '\n/settings?section=openai','/settings?section=openai\r\n',
    '/api/auth/cli/approve?code=ABC123EF&return_to=//outside.test',
])
def test_login_return_rejects_unsupported_or_ambiguous_destinations(value):
    assert post_login_destination(value)=='/'
