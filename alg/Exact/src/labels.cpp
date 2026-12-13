// 精确前缀动态规划。PSE 的两个机器人、至多两把锁、四个 PM 和四个 LP。
// 每次只加一张工单，两台机械手的交错全部进入状态图。没有束宽或打分。
// 以毫秒作整数运算。仅在完全相同的离散状态内执行逐资源时钟支配。
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <unordered_map>
#include <vector>
#include <immintrin.h>
using namespace std;
using Byte = uint8_t;
constexpr int P=4, L=8, R=12, maxStages=4, maxTrips=255;
int n, stageCount, orderCount, locks, inMask, outMask, startA, startV, depth;
int port[maxTrips], returned[maxTrips], lastStage[maxTrips], lastRank[maxTrips];
int tr[2][R][R][2], pressure[4][2];
// 一趟 Dummy 只属于一个组，产品经过所有组。previous 为前组取出的最小数量，
// 从锁直达的访问则为 0。required 为释放同一 PM 所需的本组取出数量。
struct Visit {
    int trip, pm, previous, required, prepare, proc, clean, direct;
};
struct Stage {
    Visit visits[maxTrips];
    int count=0, through[maxTrips+1]{};
} stages[maxStages];
// 每道工序有独立的放入、取出编码，Python 解码时还原工序号。
constexpr char placeCode[]="BEGJ", pickCode[]="CFHK";
struct Service { int pre=0, op=0, post=0; } svc[2][R][2];

struct State {
    Byte u=0,v=0,a=0,d=0,atr=0,vtr=0,raw=0,done=0,side=0;
    Byte placed[maxStages]{}, picked[maxStages]{};

    int held() const {
        // 从锁取出且尚未送回锁的晶圆，扣掉各 PM 组内的晶圆。
        int count=a-d;
        for(int k=0;k<stageCount;++k) count-=placed[k]-picked[k];
        return count;
    }
    uint64_t key() const {
        // 从 u 还原 a，进而还原各组已从锁取出的访问数 through[a]。
        // 已从锁取出而未进入某组的待访片必在 VTR 或 PM，合计至多 6。
        // 保存各组差值后可无损恢复全部计数，最多 8+3+4*6+3+3+18 = 59 位。
        uint64_t h=u*8+(u-a);
        for(int k=0;k<stageCount;++k){
            h=h*8+(stages[k].through[a]-placed[k]);
            h=h*8+(placed[k]-picked[k]);
        }
        h=h*8+(a-d);
        h=h*8+(d-v);
        return ((((h*16+atr)*16+vtr)*16+raw)*16+done)*4+side;
    }
};
// 每个资源保留一个释放时刻。两个机器人、两把锁和至多四个单槽 PM。
// LP 只由单手 ATR 访问。在两次 LP 访问之间有锁取放时，锁的取放
// 时间足以完成 LP 关门再开门。相邻回盒再送片则显式计入关门和开门。
// 入口在 Python 侧核对这个条件，最终回盒的关门也计入总工期。
constexpr int K=8;
struct alignas(16) Time {
    int t[K]{};
    bool le(const Time& b) const {
        auto p=_mm_cmpgt_epi32(_mm_load_si128((const __m128i*)t),_mm_load_si128((const __m128i*)b.t));
        auto q=_mm_cmpgt_epi32(_mm_load_si128((const __m128i*)(t+4)),_mm_load_si128((const __m128i*)(b.t+4)));
        return !_mm_movemask_epi8(_mm_or_si128(p,q));
    }
};
struct Label { Time clocks; uint32_t parent; char action; };
struct Edge {
    int to, r, st, approach, ready, robotTail, stationTail;
    char action;
};
struct Bounds {
    // 对任何后缀 h，总工期为 max_i(t_i + d_i(h))。g[i][j] 是所有
    // 合法后缀的 d_i(h) - d_j(h) 下界。终点各分量均为 0。
    alignas(16) int g[K][K];
    Time normalize(const Time& t) const {
        // max_i(t_i + g[i][j]) >= t_j，且与 d_j 相加不超过原工期。
        // 因此对每一条可行后缀，变换前后总工期完全相同。
        Time result;
        for(int j=0;j<K;++j)result.t[j]=t.t[0]+g[0][j];
        for(int i=1;i<K;++i)
            for(int j=0;j<K;++j)result.t[j]=max(result.t[j],t.t[i]+g[i][j]);
        return result;
    }
    void include(const Edge& e,const Bounds& child,bool first){
        // d_r = approach + q，d_s = ready + q，其中
        // q=max(robotTail + d'_r,stationTail + d'_s)，其他分量不变。
        int r=e.r, s=e.st, a=e.robotTail,b=e.stationTail;
        for(int i=0;i<K;++i){
            if(i==r || i==s)continue;
            int toQ=min(child.g[i][r]-a,child.g[i][s]-b);
            int fromQ=max(child.g[r][i]+a,child.g[s][i]+b);
            for(int j=0;j<K;++j){
                if(j==r || j==s)continue;
                g[i][j]=first?child.g[i][j]:min(g[i][j],child.g[i][j]);
            }
            g[i][r]=first?toQ-e.approach:min(g[i][r],toQ-e.approach);
            g[i][s]=first?toQ-e.ready:min(g[i][s],toQ-e.ready);
            g[r][i]=first?fromQ+e.approach:min(g[r][i],fromQ+e.approach);
            g[s][i]=first?fromQ+e.ready:min(g[s][i],fromQ+e.ready);
        }
        g[r][r]=g[s][s]=0;
        g[r][s]=first?e.approach-e.ready:min(g[r][s],e.approach-e.ready);
        g[s][r]=first?e.ready-e.approach:min(g[s][r],e.ready-e.approach);
    }
};
struct Node { State state; int begin=0,end=0; };
struct Layer { vector<Node> nodes; vector<Edge> edges; vector<Bounds> bounds; vector<Byte> reachable; };
vector<Layer> layers;
unordered_map<uint64_t,int> indexOf;
vector<uint32_t> parents;
vector<char> actions;
uint64_t total=0,tried=0,nodes=0;
void insert(vector<Label>& dest, const Time& value, uint32_t parent, char action){
    for(auto& old: dest) if(old.clocks.le(value)) return;
    for(int i=(int)dest.size()-1;i>=0;--i) if(value.le(dest[i].clocks)){
        dest[i]=dest.back();
        dest.pop_back();
    }
    dest.push_back({value,parent,action});
}

// 对当前离散状态枚举所有合法的机械手和站点选择。仅当锁内没有
// 留在反方向的晶圆时才能切压。切压在上一轮关门以后即可开始。
void expand(const State& s,Layer& current,Layer& next){
    int held=s.held();
    // 限时段取出后，VTR 的下一动作只能放入该片的后继 PM。ATR 仍可独立工作。
    int directTo=-1, directTrip=-1;
    for(int k=0;k+1<stageCount;++k){
        if(!s.picked[k]) continue;
        const auto& v=stages[k].visits[s.picked[k]-1];
        if(v.direct && s.placed[k+1]<stages[k+1].through[v.trip+1]){
            directTo=k+1;
            directTrip=v.trip;
            break;
        }
    }
    auto add=[&](State to,char action,int robot,int st,int pick,int sw,int tail,int lp){
        auto [it,created]=indexOf.emplace(to.key(),int(next.nodes.size()));
        if(created) next.nodes.push_back(Node{to});
        int prev=robot?s.vtr:s.atr;
        auto x=svc[robot][st][pick];
        int arrival=tr[robot][prev][st][robot && held>0];
        int after=0;
        if(action=='I' || action=='i'){
            auto y=svc[0][lp][1];
            int gate=0;
            if(!s.u) gate=y.pre;
            else if(prev==lp) gate=svc[0][lp][0].post+y.pre;
            arrival=max(tr[0][prev][lp][0],gate)+y.op+tr[0][lp][st][1];
        }
        if(action=='O' || action=='o'){
            auto y=svc[0][lp][0];
            after=tr[0][st][lp][1]+y.op+(s.v+1==n?y.post:0);
        }
        current.edges.push_back({it->second,robot,st,arrival,sw+x.pre,x.op+after,x.op+x.post+tail,action});
    };
    for(int k=0;k<stageCount;++k){
        if(directTo>=0 && k!=directTo) continue;
        const auto& stage=stages[k];
        int b=s.placed[k], c=s.picked[k];
        if(b<stage.through[s.a]){
            const auto& visit=stage.visits[b];
            if((directTo<0 || visit.trip==directTrip) && c>=visit.required &&
               (!visit.previous || s.picked[k-1]>=visit.previous)){
                State z=s;
                z.vtr=visit.pm;
                ++z.placed[k];
                add(z,placeCode[k],1,z.vtr,0,visit.prepare,visit.proc,0);
            }
        }
        if(directTo<0 && c<b && held<2){
            const auto& visit=stage.visits[c];
            State z=s;
            z.vtr=visit.pm;
            ++z.picked[k];
            add(z,pickCode[k],1,z.vtr,1,0,visit.clean,0);
        }
    }
    for(int j=0;j<locks;++j){
        int st=j+2,bit=1<<j;
        int raw=__builtin_popcount(s.raw),done=__builtin_popcount(s.done);
        if(!j) { raw=s.u-s.a-raw; done=s.d-s.v-done; }
        bool vac=s.side&bit, free=raw+done<2;
        if((!vac || !raw)){
            int sw=vac?pressure[st][0]:0;
            if(free && s.u<n && s.v>=returned[s.u] && (bit&inMask)){
                State z=s;
                z.atr=st; z.side&=~bit; z.raw|=j<<(s.u-s.a); ++z.u;
                add(z,j?'i':'I',0,st,0,sw,0,port[s.u]);
            }
            if(done && (s.done&1)==j){
                State z=s;
                z.atr=port[s.v]; z.side&=~bit; z.done>>=1; ++z.v;
                add(z,j?'o':'O',0,st,1,sw,0,z.atr);
            }
        }
        if(directTo<0 && (vac || !done)){
            int sw=vac?0:pressure[st][1];
            if(raw && (s.raw&1)==j && held<2){
                State z=s;
                z.vtr=st; z.side|=bit; z.raw>>=1; ++z.a;
                add(z,j?'a':'A',1,st,1,sw,0,0);
            }
            if(free && s.d<n && s.picked[lastStage[s.d]]>=lastRank[s.d] && (bit&outMask)){
                State z=s;
                z.vtr=st; z.side|=bit; z.done|=j<<(s.d-s.v); ++z.d;
                add(z,j?'d':'D',1,st,0,sw,0,0);
            }
        }
    }
}

// 输出分界面上每个前缀和所有可接续的尾段。每个尾段带一个向量 d，
// 其与前缀时钟 t 组合的精确完工时间是 max_j(t[j]+d[j])。
void suffixes(int k,int id,int root,vector<Edge>& stack){
    if(k==orderCount){
        Time d;
        for(auto it=stack.rbegin(); it!=stack.rend(); ++it){
            int q=max(d.t[it->r]+it->robotTail,d.t[it->st]+it->stationTail);
            d.t[it->r]=q+it->approach;
            d.t[it->st]=q+it->ready;
        }
        cout<<"S "<<root<<" ";
        for(const auto& e:stack) cout<<e.action;
        for(int v:d.t) cout<<" "<<v;
        cout<<"\n";
        return;
    }
    const auto& layer=layers[k];
    auto& node=layer.nodes[id];
    for(int j=node.begin;j<node.end;++j){
        auto& edge=layer.edges[j];
        if(!layers[k+1].reachable[edge.to])continue;
        stack.push_back(edge);
        suffixes(k+1,edge.to,root,stack);
        stack.pop_back();
    }
}

int main(int argc,char** argv){
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    int version;
    cin>>version>>n>>stageCount>>locks>>inMask>>outMask>>startA>>startV>>depth;
    if(!cin || version!=-4 || n<1 || n>maxTrips || stageCount<1 || stageCount>maxStages
            || locks<1 || locks>2) return 2;
    // 先编译出每组独立的队列，避免在图展开期间重复查询工序与库存前驱。
    orderCount=4*n;
    int lastVisit[L]{}, owner[L]{};
    for(int i=0;i<n;++i){
        cin>>port[i]>>returned[i];
        if(!cin || returned[i]<0 || returned[i]>i) return 2;
        int previous=0, visits=0;
        for(int k=0;k<stageCount;++k){
            int pm;
            cin>>pm;
            auto& stage=stages[k];
            if(!cin || (pm && (pm<P || pm>=L))) return 2;
            if(pm){
                if(owner[pm] && owner[pm]!=k+1) return 2;
                owner[pm]=k+1;
                auto& v=stage.visits[stage.count++];
                v={i,pm,previous,lastVisit[pm],0,0,0,0};
                cin>>v.prepare>>v.proc>>v.clean>>v.direct;
                if(!cin || v.prepare<0 || v.proc<0 || v.clean<0) return 2;
                lastVisit[pm]=previous=lastRank[i]=stage.count;
                lastStage[i]=k;
                ++visits;
            }
            stage.through[i+1]=stage.count;
        }
        if(visits!=1 && visits!=stageCount) return 2;
        orderCount+=2*visits;
    }
    for(int r=0;r<2;++r) for(int s=0;s<R;++s){
        for(auto& x:svc[r][s])cin>>x.pre>>x.op>>x.post;
        for(auto& time:tr[r][s])cin>>time[0]>>time[1];
    }
    for(int j=0;j<locks;++j)cin>>pressure[2+j][0]>>pressure[2+j][1];
    if(!cin || startA<2 || startA>=R || startV<2 || startV>=R ||
       depth<0 || depth>=orderCount || orderCount-depth>12) return 2;
    for(int i=0;i<n;++i) if(port[i]<L || port[i]>=R) return 2;
    State start;
    start.atr=startA; start.vtr=startV;

    layers.resize(orderCount+1);
    layers[0].nodes.push_back(Node{start});
    for(int k=0;k<orderCount;++k){
        auto& curr=layers[k];
        indexOf.clear();
        for(auto& node:curr.nodes){
            node.begin=curr.edges.size();
            expand(node.state,curr,layers[k+1]);
            node.end=curr.edges.size();
        }
        nodes+=curr.nodes.size();
    }
    auto& end=layers[orderCount];
    end.bounds.resize(end.nodes.size());
    end.reachable.assign(end.nodes.size(),1);
    for(int k=orderCount-1;k>=0;--k){
        auto& curr=layers[k];
        auto& next=layers[k+1];
        curr.bounds.resize(curr.nodes.size());
        curr.reachable.resize(curr.nodes.size());
        for(int i=0;i<int(curr.nodes.size());++i){
            auto& node=curr.nodes[i];
            for(int j=node.begin;j<node.end;++j){
                auto& edge=curr.edges[j];
                if(!next.reachable[edge.to])continue;
                curr.bounds[i].include(edge,next.bounds[edge.to],!curr.reachable[i]);
                curr.reachable[i]=1;
            }
        }
    }
    vector<vector<Label>> layer(1);
    layer[0].push_back({Time{},0,'-'});
    parents.push_back(0); actions.push_back('-');
    for(int k=0;k<depth;++k){
        auto& curr=layers[k];
        auto& next=layers[k+1];
        vector<vector<Label>> targets(next.nodes.size());
        for(int i=0;i<int(curr.nodes.size());++i){
            auto& node=curr.nodes[i];
            for(int j=node.begin;j<node.end;++j){
                auto& e=curr.edges[j];
                if(!next.reachable[e.to])continue;
                auto& dest=targets[e.to];
                tried+=layer[i].size();
                for(const auto& src:layer[i]){
                    Time value=src.clocks;
                    int t=max(value.t[e.r]+e.approach,value.t[e.st]+e.ready);
                    value.t[e.r]=t+e.robotTail;
                    value.t[e.st]=t+e.stationTail;
                    insert(dest,next.bounds[e.to].normalize(value),src.parent,e.action);
                }
            }
        }
        layer.swap(targets);
        curr=Layer{};  // 前驱路径单独保存，已经处理的图层不再使用。
        int mx=0, size=0;
        for(auto& front:layer){
            mx=max(mx,(int)front.size());
            size+=front.size();
            for(auto& v:front){
                if(parents.size()>=UINT32_MAX)return 3;
                parents.push_back(v.parent);actions.push_back(v.action);
                v.parent=parents.size()-1;
            }
        }
        if(argc>1 && (k+1)%6==0) cerr<<k+1<<" "<<layer.size()<<" "<<size<<" "<<mx<<" "<<parents.size()<<'\n';
        total+=size;
        if(!size) return 3;
    }
    cout<<nodes<<" "<<total<<" "<<tried<<'\n';
    for(int i=0;i<int(layer.size());++i)for(const auto& v:layer[i]){
        string path(depth,' ');
        uint32_t id=v.parent;
        for(int j=depth-1;j>=0;--j){
            path[j]=actions[id];id=parents[id];
        }
        cout<<"P "<<i<<" "<<(path.empty()?"-":path);
        for(int t:v.clocks.t)cout<<" "<<t;
        cout<<"\n";
    }
    vector<Edge> stack;
    for(int i=0;i<int(layer.size());++i)
        if(!layer[i].empty()) suffixes(depth,i,i,stack);
}
