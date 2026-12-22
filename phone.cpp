// Read-only Windows Portable Devices bridge. Calls stay on one worker thread.
#include <windows.h>
#include <PortableDeviceApi.h>
#include <PortableDevice.h>
#include <wrl/client.h>
#include <vector>
#include <memory>
using Microsoft::WRL::ComPtr;
using Row = BOOL (*)(LPCWSTR, LPCWSTR, int, ULONGLONG);
using Block = BOOL (*)(const void*, DWORD);
#define API extern "C" __declspec(dllexport) HRESULT
#define CHECK(op) do { HRESULT result = (op); if (FAILED(result)) return result; } while (0)
struct Text {
    PWSTR p = nullptr;
    ~Text() { CoTaskMemFree(p); }
};
struct Session {
    ComPtr<IPortableDevice> device;
    ComPtr<IPortableDeviceContent> content;
    ComPtr<IPortableDeviceProperties> props;
    ComPtr<IPortableDeviceResources> data;
    ComPtr<IPortableDeviceKeyCollection> keys;
};
static thread_local Session* s = nullptr;
API finishPhone() {
    if (s) {
        delete s;
        s = nullptr;
        CoUninitialize();
    }
    return S_OK;
}
API devices(Row emit) try {
    finishPhone();
    CHECK(CoInitializeEx(nullptr, COINIT_MULTITHREADED));
    struct Cleanup { ~Cleanup(){ CoUninitialize(); } } cleanup;
    ComPtr<IPortableDeviceManager> manager;
    CHECK(CoCreateInstance(CLSID_PortableDeviceManager,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&manager)));
    DWORD count = 0;
    CHECK(manager->GetDevices(nullptr, &count));
    if (!count) return S_OK;
    struct Names {
        std::vector<PWSTR> ids;
        ~Names(){ for(auto id:ids) CoTaskMemFree(id); }
    } list;
    list.ids.resize(count);
    CHECK(manager->GetDevices(list.ids.data(), &count));
    for(auto id:list.ids) if(id) {
        WCHAR label[1024] = {};
        DWORD len = ARRAYSIZE(label);
        if(FAILED(manager->GetDeviceFriendlyName(id,label,&len)) || !label[0]){
            len = ARRAYSIZE(label);
            if(FAILED(manager->GetDeviceDescription(id,label,&len))) label[0]=0;
        }
        if(!emit(id,*label ? label : L"USB",1,0)) return E_ABORT;
    }
    return S_OK;
} catch(...) { return E_FAIL; }
API startPhone(LPCWSTR id) try {
    finishPhone();
    auto session = std::make_unique<Session>();
    CHECK(CoInitializeEx(nullptr, COINIT_MULTITHREADED));
    s = session.release();
    ComPtr<IPortableDeviceValues> client;
    CHECK(CoCreateInstance(CLSID_PortableDeviceValues,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&client)));
    CHECK(client->SetStringValue(WPD_CLIENT_NAME,L"Photo Passport"));
    CHECK(client->SetUnsignedIntegerValue(WPD_CLIENT_DESIRED_ACCESS,GENERIC_READ));
    CHECK(CoCreateInstance(CLSID_PortableDeviceFTM,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&s->device)));
    CHECK(s->device->Open(id,client.Get()));
    CHECK(s->device->Content(&s->content));
    CHECK(s->content->Properties(&s->props));
    CHECK(s->content->Transfer(&s->data));
    CHECK(CoCreateInstance(CLSID_PortableDeviceKeyCollection,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&s->keys)));
    CHECK(s->keys->Add(WPD_OBJECT_NAME));
    CHECK(s->keys->Add(WPD_OBJECT_ORIGINAL_FILE_NAME));
    CHECK(s->keys->Add(WPD_OBJECT_CONTENT_TYPE));
    CHECK(s->keys->Add(WPD_OBJECT_SIZE));
    return S_OK;
} catch(...) { return E_FAIL; }
API children(LPCWSTR parent, Row emit) try {
    if(!s || !s->keys) return E_UNEXPECTED;
    ComPtr<IEnumPortableDeviceObjectIDs> items;
    CHECK(s->content->EnumObjects(0,parent,nullptr,&items));
    for(;;) {
        Text id, file, name;
        DWORD got = 0;
        CHECK(items->Next(1,&id.p,&got));
        if(!got) return S_OK;
        ComPtr<IPortableDeviceValues> v;
        CHECK(s->props->GetValues(id.p,s->keys.Get(),&v));
        GUID type = {};
        CHECK(v->GetGuidValue(WPD_OBJECT_CONTENT_TYPE,&type));
        bool folder = type==WPD_CONTENT_TYPE_FOLDER || type==WPD_CONTENT_TYPE_FUNCTIONAL_OBJECT;
        v->GetStringValue(WPD_OBJECT_ORIGINAL_FILE_NAME,&file.p);
        v->GetStringValue(WPD_OBJECT_NAME,&name.p);
        ULONGLONG size = 0;
        v->GetUnsignedLargeIntegerValue(WPD_OBJECT_SIZE,&size);
        LPCWSTR label = file.p && *file.p ? file.p : name.p;
        if(!emit(id.p,label && *label ? label : id.p,folder,size)) return E_ABORT;
    }
} catch(...) { return E_FAIL; }
API readPhone(LPCWSTR id, Block block) try {
    if(!s || !s->data) return E_UNEXPECTED;
    ComPtr<IStream> stream;
    DWORD optimal = 0;
    CHECK(s->data->GetStream(id,WPD_RESOURCE_DEFAULT,STGM_READ,&optimal,&stream));
    std::vector<BYTE> buf(optimal && optimal<=4194304 ? optimal : 262144);
    for(;;) {
        DWORD got = 0;
        HRESULT hr = stream->Read(buf.data(),static_cast<ULONG>(buf.size()),&got);
        CHECK(hr);
        if(got && !block(buf.data(),got)) return E_ABORT;
        if(!got || hr==S_FALSE) return S_OK;
    }
} catch(...) { return E_FAIL; }
