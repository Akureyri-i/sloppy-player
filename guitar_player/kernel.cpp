// The arranger's inner loops, called from Python (native.py). tools/build_kernel.py builds
// kernel.dll from this file.
//
// Plain integer and double arithmetic in a fixed order, without threads or fused
// multiply-add: the same score gives the same arrangement on every computer.
#include <algorithm>
#include <array>
#include <climits>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <limits>
#include <unordered_map>
#include <utility>
#include <vector>

#define KERNEL extern "C" __declspec(dllexport)
#define TEXT_OF(x) #x
#define TEXT(x) TEXT_OF(x)

// SHA-256 of the kernel.cpp this library was built from.
KERNEL const char *kernel_source() { return TEXT(KERNEL_SOURCE); }


// ---------------------------------------------------------------------------------------
// Octaves (joint.py)
namespace {

// The links with the highest total gain, each start and each end used at most once. Shortest
// augmenting paths over integer costs; a start may stay unlinked at no cost.
class Matcher {
    struct Edge { int end, next; int64_t cost; };
    std::vector<Edge> edges;
    std::vector<int> first, used_by, from, reached;     // first edge of a start; an end's start; the start an end is reached from
    std::vector<int64_t> price, end_price, distance;
    std::vector<char> done;
    std::vector<std::pair<int, int64_t>> visited;

    void insert(int start) {
        price[start] = 0;
        for (int e = first[start]; e >= 0; e = edges[e].next)
            price[start] = std::min(price[start], edges[e].cost - end_price[edges[e].end]);
        reached.clear();
        visited.assign(1, {start, 0});
        int64_t here = 0, unlinked = -price[start];     // the way so far; the cheapest way that leaves a start unlinked
        int at = start, leave = start, free_end = -1;
        while (true) {
            for (int e = first[at]; e >= 0; e = edges[e].next) {
                const int b = edges[e].end;
                const int64_t d = here + edges[e].cost - price[at] - end_price[b];
                if (done[b] || (from[b] >= 0 && d >= distance[b])) continue;
                if (from[b] < 0) reached.push_back(b);
                from[b] = at;
                distance[b] = d;
            }
            int nearest = -1;
            for (int b : reached)
                if (!done[b] && (nearest < 0 || distance[b] < distance[nearest] || (distance[b] == distance[nearest] && b < nearest))) nearest = b;
            if (nearest < 0 || unlinked <= distance[nearest]) { here = unlinked; break; }
            done[nearest] = 1;
            here = distance[nearest];
            if (used_by[nearest] < 0) { free_end = nearest; break; }
            at = used_by[nearest];
            visited.push_back({at, here});
            if (here - price[at] < unlinked) { unlinked = here - price[at]; leave = at; }
        }
        for (auto &v : visited) price[v.first] += here - v.second;
        for (int b : reached) if (done[b]) end_price[b] -= here - distance[b];
        if (free_end < 0 && leave != start) { free_end = link[leave]; link[leave] = -1; }
        for (int b = free_end; b >= 0;) {               // move the links along the way
            const int a = from[b], next = a == start ? -1 : link[a];
            link[a] = b;
            used_by[b] = a;
            b = next;
        }
        for (int b : reached) { done[b] = 0; from[b] = -1; }
    }

public:
    std::vector<int> link;                               // the end of each start, -1 none

    void reset(int count) {
        edges.clear();
        first.assign(count, -1); used_by.assign(count, -1); from.assign(count, -1); link.assign(count, -1);
        price.assign(count, 0); end_price.assign(count, 0); distance.assign(count, 0);
        done.assign(count, 0);
    }
    void add(int start, int end, double gain) {
        if (gain > 0) { edges.push_back({end, first[start], -int64_t(std::nearbyint(gain * 1e6))}); first[start] = int(edges.size()) - 1; }
    }
    void solve() { for (int a = 0; a < int(link.size()); ++a) if (first[a] >= 0) insert(a); }
};

// Cost of the interval `before` (semitones, upper minus lower) once the upper note moves
// `octaves` more than the lower one.
double upright(int before, int octaves) {
    const int after = before + 12 * octaves;
    if (!before) return std::abs(after) * 4;
    return std::abs(after - before) * .12 + (before * after < 0) * 9 + (after == 0) * 90 + (std::abs(before) >= 12 && std::abs(after) < 5) * 5;
}

// A sum of doubles as Python's sum() makes it (compensated).
struct Sum {
    double total = 0., lost = 0.;
    void add(double x) {
        const double t = total + x;
        lost += std::fabs(total) >= std::fabs(x) ? (total - t) + x : (x - t) + total;
        total = t;
    }
    double value() const { return total + lost; }
};

const double NEW_VOICE = 14, NEAR_LINK = .08, FAR_LINK = .7;
const int SHORT = 40, STATES = 3000;                     // a piece of up to SHORT notes is searched whole, with this many states

struct Octaves {
    int notes; const int *pitch, *low, *high; const double *boundary;
    int links; const int *from, *to; const double *score;
    int offset;
    std::vector<double> unlikely;                        // per link: what its score costs
    std::vector<std::vector<double>> costs;              // per link: by both octaves, made when first needed

    // What a link costs with its notes in these octaves.
    double cost(int link, int ka, int kb) {
        const int a = from[link], b = to[link], width = high[b] - low[b] + 1;
        auto &table = costs[link];
        if (table.empty()) {
            const int before = pitch[b] - pitch[a];
            for (int x = low[a]; x <= high[a]; ++x) for (int y = low[b]; y <= high[b]; ++y) {
                const int after = before + 12 * (y - x);
                const double jump = (std::abs(after - before) * .65 + (x != y) * 4 + (before * after < 0) * 9) * (1 - .7 * boundary[b]);
                table.push_back(jump + unlikely[link]);
            }
        }
        return table[(ka - low[a]) * width + kb - low[b]];
    }
    double fresh(int note) const { return NEW_VOICE * (1 - .75 * boundary[note]); }      // a voice begins here
};

// One window: the notes of some neighbouring onsets, and everything that ties them.
class Window {
    struct Interval { int lower, upper, before; };
    Octaves &o;
    Matcher &matcher;
    const std::vector<int> &notes;                       // the window's notes
    const std::vector<int> &inside;                      // place of each note in the window, -1 outside
    const std::vector<int> &near, &far;                  // links within the window; strong ones across its edge
    std::vector<Interval> intervals;                     // notes struck together
    std::vector<std::vector<int>> beside, themes, unisons;
    std::vector<std::pair<int, int>> repeats;
    std::vector<char> reachable;                         // notes some link leads to
    std::unordered_map<int64_t, int> link_of;

public:
    std::vector<int> octave, voice;                      // the octave of every note; per place: the link that goes on from it
    double least;

    Window(Octaves &o, Matcher &matcher, const std::vector<int> &notes, const std::vector<int> &inside, const std::vector<int> &near, const std::vector<int> &far,
           int groups, const int *group_at, const int *group_notes, int motifs, const int *motif_from, const int *motif_to, const int *current)
        : o(o), matcher(matcher), notes(notes), inside(inside), near(near), far(far), beside(notes.size()), themes(notes.size()), reachable(notes.size(), 0),
          octave(current, current + o.notes)
    {
        for (int g = 0; g < groups; ++g) {
            const int *chord = group_notes + group_at[g], size = group_at[g + 1] - group_at[g];
            std::vector<char> seen(size, 0);
            for (int x = 0; x < size; ++x) {
                const int a = chord[x];
                std::vector<int> same;
                for (int y = x; y < size; ++y) if (!seen[y] && o.pitch[chord[y]] == o.pitch[a]) { same.push_back(chord[y]); seen[y] = 1; }
                if (same.size() > 1) unisons.push_back(same);
                for (int y = x + 1; y < size; ++y) {
                    const int b = chord[y], before = o.pitch[b] - o.pitch[a];
                    // Huge orchestral onsets: neighbouring notes and octave doublings only.
                    if (!before || (size > 16 && y > x + 2 && before % 12)) continue;
                    intervals.push_back({a, b, before});
                    beside[inside[a]].push_back(b);
                    beside[inside[b]].push_back(a);
                }
            }
        }
        for (int m = 0; m < motifs; ++m) {
            const int a = motif_from[m], b = motif_to[m];
            if (inside[a] < 0 && inside[b] < 0) continue;
            repeats.push_back({a, b});
            if (inside[a] >= 0) themes[inside[a]].push_back(b);
            if (inside[b] >= 0) themes[inside[b]].push_back(a);
        }
        for (int link : near) { reachable[inside[o.to[link]]] = 1; link_of[pair(o.from[link], o.to[link])] = link; }
        voice = links(octave, false);
        least = energy(octave, voice);
    }

    static int64_t pair(int a, int b) { return int64_t(a) << 32 | b; }

    // The best links for these octaves, or as if octaves did not matter.
    std::vector<int> links(const std::vector<int> &k, bool any_octave) {
        matcher.reset(int(notes.size()));
        for (int link : near) {
            const int a = o.from[link], b = o.to[link];
            matcher.add(inside[a], inside[b], o.fresh(b) - (any_octave ? o.unlikely[link] : o.cost(link, k[a], k[b])));
        }
        matcher.solve();
        std::vector<int> chosen(notes.size(), -1);
        for (size_t a = 0; a < notes.size(); ++a) if (matcher.link[a] >= 0) chosen[a] = link_of[pair(notes[a], notes[matcher.link[a]])];
        return chosen;
    }

    double energy(const std::vector<int> &k, const std::vector<int> &chosen) {
        Sum moved, chords, joined, begun, edge;
        int64_t repeated = 0;
        std::vector<char> led(notes.size(), 0);
        for (int i : notes) moved.add(std::abs(12 * k[i] - o.offset) * .13);
        for (auto &x : intervals) chords.add(upright(x.before, k[x.upper] - k[x.lower]));
        for (int link : chosen) if (link >= 0) { joined.add(o.cost(link, k[o.from[link]], k[o.to[link]])); led[inside[o.to[link]]] = 1; }
        for (size_t b = 0; b < notes.size(); ++b) if (reachable[b] && !led[b]) begun.add(o.fresh(notes[b]));
        for (auto &r : repeats) repeated += 3 * std::abs(k[r.first] - k[r.second]);
        for (int link : far) edge.add(.8 * o.score[link] * std::abs(k[o.from[link]] - k[o.to[link]]));
        return moved.value() + chords.value() + joined.value() + begun.value() + double(repeated) + edge.value();
    }

    // What a note costs in this octave by itself: its move, the notes struck with it, the same
    // passage elsewhere.
    double standing(int place, int k) const {
        const int i = notes[place];
        double cost = std::abs(12 * k - o.offset) * .13;
        for (int other : beside[place])
            cost += o.pitch[i] < o.pitch[other] ? upright(o.pitch[other] - o.pitch[i], octave[other] - k) : upright(o.pitch[i] - o.pitch[other], k - octave[other]);
        int64_t repeated = 0;
        for (int other : themes[place]) repeated += 3 * std::abs(k - octave[other]);
        return cost + double(repeated);
    }

    // The same with its links from the note before it (link, or -1) and to the next, each given
    // up where that is cheaper.
    double alone(int note, int k, int previous) {
        const int next = voice[inside[note]];
        double cost = standing(inside[note], k);
        if (previous >= 0) cost += std::min(o.fresh(note), o.cost(previous, octave[o.from[previous]], k));
        if (next >= 0) cost += std::min(o.fresh(o.to[next]), o.cost(next, k, octave[o.to[next]]));
        return cost;
    }

    // The best octaves for a whole voice (places in the window, linked one to the next), all
    // other notes as they are.
    std::vector<int> moved(const std::vector<int> &path, const std::vector<int> &chosen) {
        std::vector<std::vector<std::pair<double, int>>> steps(path.size());                // per octave: cost up to here, the octave before
        for (size_t s = 0; s < path.size(); ++s) {
            const int i = notes[path[s]];
            for (int k = o.low[i]; k <= o.high[i]; ++k) {
                double cost = standing(path[s], k);
                int before = 0;
                if (s) {
                    const int link = chosen[path[s - 1]], previous = notes[path[s - 1]];
                    double best = 0.;
                    for (int p = o.low[previous]; p <= o.high[previous]; ++p) {
                        const double c = steps[s - 1][p - o.low[previous]].first + o.cost(link, p, k);
                        if (p == o.low[previous] || c < best) { best = c; before = p; }
                    }
                    cost += best;
                }
                steps[s].push_back({cost, before});
            }
        }
        const auto &last = steps.back();
        size_t best = 0;
        for (size_t x = 1; x < last.size(); ++x) if (last[x].first < last[best].first) best = x;
        std::vector<int> result = octave;
        int k = o.low[notes[path.back()]] + int(best);
        for (size_t s = path.size(); s-- > 0;) { const int i = notes[path[s]]; result[i] = k; k = steps[s][k - o.low[i]].second; }
        for (auto &same : unisons)                       // notes in unison stay together
            for (int i : same) if (result[i] != octave[i]) { const int moved_to = result[i]; for (int j : same) result[j] = moved_to; break; }
        return result;
    }

    // Moves whole voices as long as the window as a whole costs less.
    void improve() {
        for (int round = 0; round < 3; ++round) {
            const std::vector<int> chosen = round ? voice : links(octave, true);
            std::vector<int> next(notes.size(), -1);
            std::vector<char> follows(notes.size(), 0);
            for (size_t a = 0; a < notes.size(); ++a) if (chosen[a] >= 0) { next[a] = inside[o.to[chosen[a]]]; follows[next[a]] = 1; }
            bool better = false;
            for (int first = 0; first < int(notes.size()); ++first) {
                if (follows[first] || next[first] < 0) continue;
                std::vector<int> path{first};
                while (next[path.back()] >= 0) path.push_back(next[path.back()]);
                std::vector<int> candidate = moved(path, chosen);
                if (candidate == octave) continue;
                std::vector<int> relinked = links(candidate, false);
                const double cost = energy(candidate, relinked);
                if (cost < least - 1e-6) { octave = std::move(candidate); voice = std::move(relinked); least = cost; better = true; }
            }
            if (round && !better) break;                 // the next round would try the same
        }
    }

    // Octaves and links of all notes together, note by note, keeping the best states: in a
    // short piece this finds what moving one voice after another cannot (two voices that only
    // gain together). The window has to be the whole piece.
    void search_whole() {
        struct State { double cost; uint64_t linked; std::array<int8_t, SHORT> octave; };     // linked: the notes that already go on
        const int count = int(notes.size());
        std::vector<State> states(1), next;
        states[0].cost = 0.; states[0].linked = 0; states[0].octave.fill(0);
        for (int p = 0; p < count; ++p) {
            const int i = notes[p];
            next.clear();
            for (const State &s : states) for (int k = o.low[i]; k <= o.high[i]; ++k) {
                double cost = s.cost + std::abs(12 * k - o.offset) * .13;
                bool together = true;                    // notes in unison stay together
                for (auto &same : unisons) if (std::find(same.begin(), same.end(), i) != same.end()) together &= inside[same[0]] >= p || s.octave[inside[same[0]]] == k;
                if (!together) continue;
                for (auto &x : intervals) if (x.upper == i) cost += upright(x.before, k - s.octave[inside[x.lower]]);
                for (int other : themes[p]) if (inside[other] < p) cost += 3 * std::abs(k - s.octave[inside[other]]);
                auto put = [&](double total, uint64_t linked) { next.push_back(s); next.back().cost = total; next.back().linked = linked; next.back().octave[p] = int8_t(k); };
                put(cost + (reachable[p] ? o.fresh(i) : 0.), s.linked);
                for (int link : near) if (o.to[link] == i) {
                    const int a = inside[o.from[link]];
                    if (!(s.linked >> a & 1)) put(cost + o.cost(link, s.octave[a], k), s.linked | uint64_t(1) << a);
                }
            }
            const size_t keep = std::min(next.size(), size_t(STATES));
            std::partial_sort(next.begin(), next.begin() + keep, next.end(), [](const State &x, const State &y) {
                return x.cost != y.cost ? x.cost < y.cost : x.linked != y.linked ? x.linked < y.linked : x.octave < y.octave;
            });
            states.assign(next.begin(), next.begin() + keep);
        }
        std::vector<int> candidate = octave;
        for (int p = 0; p < count; ++p) candidate[notes[p]] = states[0].octave[p];
        std::vector<int> relinked = links(candidate, false);
        const double cost = energy(candidate, relinked);
        if (cost < least - 1e-6) { octave = std::move(candidate); voice = std::move(relinked); least = cost; }
    }
};

}  // namespace

// The octave of every note (current: where to start, and the result) and the links between
// notes of one voice, in windows of neighbouring onsets swept forwards, then back. Groups:
// notes struck together; motifs: notes of repeated passages. Returns how many links are
// written to out_links; gained: how much less the windows cost than at the start.
KERNEL int place_octaves(
    int notes, const int *pitch, const int *low, const int *high, const double *boundary,
    int groups, const int *group_at, const int *group_notes,
    int links, const int *from, const int *to, const double *score,
    int motifs, const int *motif_from, const int *motif_to,
    int offset, int window_notes, int overlap_notes, int passes, int *current, int *out_links, double *gained)
{
    std::vector<std::pair<int, int>> windows;            // of groups, each overlapping the one before
    for (int first = 0; first < groups;) {
        int end = first, count = 0;
        while (end < groups && (count < window_notes || end == first)) { count += group_at[end + 1] - group_at[end]; ++end; }
        windows.push_back({first, end});
        if (end == groups) break;
        int start = end, seen = 0;
        while (start > first + 1 && seen < overlap_notes) { --start; seen += group_at[start + 1] - group_at[start]; }
        first = start;
    }
    Octaves o{notes, pitch, low, high, boundary, links, from, to, score, offset};
    o.costs.resize(links);
    std::vector<std::vector<int>> touching(notes);
    for (int link = 0; link < links; ++link) {
        o.unlikely.push_back(-std::log(std::max(.02, score[link])) * 3);
        touching[from[link]].push_back(link);
        touching[to[link]].push_back(link);
    }
    Matcher matcher;
    std::vector<int> inside(notes, -1);
    std::vector<char> chosen(links, 0);
    *gained = 0.;
    const int count = int(windows.size());
    for (int n = 0; n < passes * count; ++n) {
        const auto range = windows[n / count % 2 ? count - 1 - n % count : n % count];
        const std::vector<int> members(group_notes + group_at[range.first], group_notes + group_at[range.second]);
        for (size_t place = 0; place < members.size(); ++place) inside[members[place]] = int(place);
        std::vector<int> around, near, far;
        for (int i : members) around.insert(around.end(), touching[i].begin(), touching[i].end());
        std::sort(around.begin(), around.end());
        around.erase(std::unique(around.begin(), around.end()), around.end());
        for (int link : around) {
            const bool both = inside[from[link]] >= 0 && inside[to[link]] >= 0;
            if (both && score[link] >= NEAR_LINK) near.push_back(link);
            if (!both && score[link] >= FAR_LINK) far.push_back(link);
            if (both) chosen[link] = 0;
        }
        Window window(o, matcher, members, inside, near, far, range.second - range.first, group_at + range.first, group_notes, motifs, motif_from, motif_to, current);
        const double before = window.least;
        window.improve();
        if (count == 1 && notes <= SHORT) window.search_whole();
        *gained += before - window.least;
        std::copy(window.octave.begin(), window.octave.end(), current);
        for (int link : window.voice) if (link >= 0) chosen[link] = 1;
        for (int i : members) inside[i] = -1;
    }
    int found = 0;
    for (int link = 0; link < links; ++link) if (chosen[link]) out_links[found++] = link;
    return found;
}

// What every note costs in each of the octaves from low to low + octaves - 1 (out, by note and
// octave), all other notes as they are: place_octaves' own costs, a link given up where that
// is cheaper.
KERNEL void octave_costs(
    int notes, const int *pitch, const int *low, const int *high, const double *boundary,
    int groups, const int *group_at, const int *group_notes,
    int links, const int *from, const int *to, const double *score,
    int motifs, const int *motif_from, const int *motif_to,
    int offset, const int *current, int octaves, double *out)
{
    Octaves o{notes, pitch, low, high, boundary, links, from, to, score, offset};
    o.costs.resize(links);
    std::vector<int> members(group_notes, group_notes + notes), inside(notes), near, far;
    for (int place = 0; place < notes; ++place) inside[members[place]] = place;
    for (int link = 0; link < links; ++link) {
        o.unlikely.push_back(-std::log(std::max(.02, score[link])) * 3);
        if (score[link] >= NEAR_LINK) near.push_back(link);
    }
    Matcher matcher;
    Window window(o, matcher, members, inside, near, far, groups, group_at, group_notes, motifs, motif_from, motif_to, current);
    std::vector<int> previous(notes, -1);
    for (int link : window.voice) if (link >= 0) previous[to[link]] = link;
    for (int i = 0; i < notes; ++i) for (int k = low[i]; k <= std::min(high[i], low[i] + octaves - 1); ++k)
        out[i * octaves + k - low[i]] = window.alone(i, k, previous[i]);
}


// ---------------------------------------------------------------------------------------
// Strings and moments (engine.schedule)
namespace {

struct Slot { int string; double at; };                  // a string free to be plucked at this moment

// As many voices as possible, the heaviest first, each on a slot of its own at the least
// cost: augmenting paths over residual edges, so an earlier choice can still move.
class SlotMatching {
    struct Edge { int to, back; bool open; double cost; };
    std::vector<std::vector<Edge>> graph;
    std::vector<double> distance;
    std::vector<int> from, by, queue;
    std::vector<char> queued;
    int voices = 0, sink = 0;

public:
    void reset(int voice_count, int slots) {
        voices = voice_count;
        sink = 1 + voices + slots;
        if (int(graph.size()) <= sink) graph.resize(sink + 1);
        for (int node = 0; node <= sink; ++node) graph[node].clear();
    }
    void edge(int a, int b, double cost) {
        graph[a].push_back({b, int(graph[b].size()), true, cost});
        graph[b].push_back({a, int(graph[a].size()) - 1, false, -cost});
    }
    int voice(int i) const { return 1 + i; }
    int slot(int j) const { return 1 + voices + j; }
    int end() const { return sink; }

    std::vector<int> solve() {                           // the slot of each voice, -1 none
        while (true) {
            distance.assign(sink + 1, std::numeric_limits<double>::infinity());
            from.assign(sink + 1, -1); by.assign(sink + 1, 0); queued.assign(sink + 1, 0);
            distance[0] = 0;
            queue.assign(1, 0);
            for (size_t head = 0; head < queue.size(); ++head) {
                const int a = queue[head];
                queued[a] = 0;
                const double here = distance[a];
                for (int x = 0; x < int(graph[a].size()); ++x) {
                    const Edge &e = graph[a][x];
                    if (!e.open || !(here + e.cost < distance[e.to] - 1e-10)) continue;
                    distance[e.to] = here + e.cost;
                    from[e.to] = a;
                    by[e.to] = x;
                    if (!queued[e.to]) { queue.push_back(e.to); queued[e.to] = 1; }
                }
            }
            if (from[sink] < 0) break;
            for (int b = sink; b; b = from[b]) { Edge &e = graph[from[b]][by[b]]; e.open = false; graph[b][e.back].open = true; }
        }
        std::vector<int> chosen(voices, -1);
        for (int i = 0; i < voices; ++i)
            for (const Edge &e : graph[voice(i)]) if (e.to > voices && !e.open) chosen[i] = e.to - 1 - voices;
        return chosen;
    }
};

}  // namespace

// The string (out_string, -1: no room) and the moment (out_time) of every note, group by
// group. A string is busy for `width` after each press; a note may come up to max_delay late.
// fixed: the string a note must keep, or -1. one_note (games where a string sounds one note at
// a time): a note still ringing costs `cut` per second lost, a fret moved costs `move`.
KERNEL void schedule(
    int groups, const int *group_at, const double *start, const double *end, const int *pitch, const double *weight, const int *fixed,
    const int *tuning, int frets, double speed, double width, double max_delay, double repeat_interval,
    int one_note, double sound_length, double cut, double move, int *out_string, double *out_time)
{
    std::vector<std::pair<double, double>> busy[6];
    std::unordered_map<int, double> due;                 // when a pitch may sound again
    double until[6] = {}, ringing[6] = {};
    int position = 0;
    std::vector<Slot> slots;
    SlotMatching matching;
    for (int g = 0; g < groups; ++g) {
        const int first = group_at[g], count = group_at[g + 1] - first;
        double at = start[first];
        for (int k = 1; k < count; ++k) at = std::max(at, start[first + k]);
        at /= speed;
        const double deadline = at + max_delay + 1e-9;
        slots.clear();
        for (int s = 0; s < 6; ++s) {
            auto &taken = busy[s];
            taken.erase(std::remove_if(taken.begin(), taken.end(), [&](const std::pair<double, double> &b) { return !(b.second > at + 1e-9); }), taken.end());
            std::sort(taken.begin(), taken.end());
            double cursor = at;
            for (auto &b : taken) {
                for (; cursor + width <= b.first + 1e-9 && cursor <= deadline; cursor += width) slots.push_back({s, cursor});
                cursor = std::max(cursor, b.second);
                if (cursor > deadline) break;
            }
            for (; cursor <= deadline; cursor += width) slots.push_back({s, cursor});
        }
        matching.reset(count, int(slots.size()));
        for (int i = 0; i < count; ++i) {
            const int n = first + i;
            const double intended = start[n] / speed, latest = intended + max_delay + 1e-9;
            const auto again = due.find(pitch[n]);
            matching.edge(0, matching.voice(i), -1000 * weight[n]);
            for (int j = 0; j < int(slots.size()); ++j) {
                const int s = slots[j].string, fret = pitch[n] - tuning[s];
                const double t = slots[j].at;
                if ((fixed[n] >= 0 && s != fixed[n]) || fret < 0 || fret >= frets || t > latest || t + 1e-9 < (again == due.end() ? 0. : again->second)) continue;
                double cost = (t - intended) * 100 + fret * .002;
                if (one_note) cost += cut * ringing[s] * std::min(std::max(0., until[s] - t), 2.) + move * std::abs(fret - position);
                matching.edge(matching.voice(i), matching.slot(j), cost);
            }
        }
        for (int j = 0; j < int(slots.size()); ++j) matching.edge(matching.slot(j), matching.end(), 0);
        const std::vector<int> chosen = matching.solve();
        int last = -1;                                   // the first of the notes struck last
        for (int i = 0; i < count; ++i) {
            const int n = first + i;
            out_string[n] = -1;
            if (chosen[i] < 0) continue;
            const Slot slot = slots[chosen[i]];
            out_string[n] = slot.string;
            out_time[n] = slot.at;
            busy[slot.string].push_back({slot.at, slot.at + width});
            due[pitch[n]] = slot.at + repeat_interval;
            until[slot.string] = std::min(end[n] / speed, slot.at + sound_length);
            ringing[slot.string] = weight[n];
            if (last < 0 || slot.at > out_time[last]) last = n;
        }
        if (one_note && last >= 0) position = pitch[last] - tuning[out_string[last]];
    }
}


// ---------------------------------------------------------------------------------------
// Steps of a Snowday song (snowsong.py)
namespace {

// A left-hand shape: per string its fret + 1 (0: unused), one byte each, the low E highest,
// so that shapes compare like lists of frets.
typedef uint64_t Shape;
inline int place(int string) { return 8 * (5 - string); }
inline Shape held(int string, int fret) { return Shape(fret + 1) << place(string); }
inline int fret_of(Shape shape, int string) { return int(shape >> place(string) & 255) - 1; }
inline Shape used(Shape shape) { return ((shape + 0x7F7F7F7F7F7Full) >> 7 & 0x010101010101ull) * 255; }      // 255 where a string is used
inline bool within(Shape a, Shape b) { return !((a ^ b) & used(a)); }      // b holds every string of a at the same fret

struct Rules { int step, stretch, fret, cut, close, span, reach; };        // costs and limits: see snowsong.py

struct Hand {
    const int *open; const Rules &rules;                 // open: the frets the open strings sound at; null: no hand has to hold it
    // What of a shape one hand cannot hold, as a cost.
    int64_t strain(Shape shape) const {
        if (!open) return 0;
        int low = 99, high = -1, count = 0, above = 0, fingers[6];
        for (int s = 0; s < 6; ++s) {
            const int fret = fret_of(shape, s);
            if (fret > std::max(open[s], -1)) { fingers[count] = fret - open[s]; low = std::min(low, fingers[count]); high = std::max(high, fingers[count]); ++count; }
        }
        if (!count) return 0;
        for (int k = 0; k < count; ++k) above += fingers[k] > low;
        return int64_t(rules.stretch) * (std::max(0, high - low - rules.span) + std::max(0, above - 3));
    }
};

typedef std::array<int8_t, 6> Strings;                   // per note its string (a moment has at most one note a string)
struct Way { int64_t cost; int frets, version; Shape shape; Strings strings; };     // one way to play an onset

// Every way to put the notes on strings of their own.
class Placer {
    const int *tuning, frets; const Hand &hand; const Rules &rules;
    const int *pitch = nullptr, *fixed = nullptr;
    int count = 0;
    Strings strings{};
    std::vector<Way> *found = nullptr;

    void walk(int k, Shape shape, int sum, int low, int high) {
        if (k == count) {
            const int cost = rules.fret * sum;
            found->push_back({cost + hand.strain(shape), cost, 0, shape, strings});
            return;
        }
        for (int s = 0; s < 6; ++s) {
            const int fret = pitch[k] - tuning[s];
            if ((fixed[k] >= 0 && s != fixed[k]) || fret < 0 || fret >= frets || shape >> place(s) & 255) continue;
            const int up = hand.open ? std::max(0, fret - hand.open[s]) : 0;
            const int lower = up ? (high ? std::min(low, up) : up) : low, higher = up ? std::max(high, up) : high;
            if (higher - lower > rules.reach) continue;
            strings[k] = int8_t(s);
            walk(k + 1, shape | held(s, fret), sum + fret, lower, higher);
        }
    }

public:
    Placer(const int *tuning, int frets, const Hand &hand, const Rules &rules) : tuning(tuning), frets(frets), hand(hand), rules(rules) {}
    void place_notes(int notes, const int *pitches, const int *fixed_strings, std::vector<Way> &ways) {
        count = notes; pitch = pitches; fixed = fixed_strings; found = &ways;
        strings.fill(0);
        walk(0, 0, 0, 0, 0);
    }
};

struct Sounding { double time, wanted, weight; int pitch; };               // a note: struck, still wanted until
struct Used { int before; Shape shape; };                // the shapes of the steps so far, newest first

struct State {
    int64_t cost; Shape shape;                           // 0 before the first step
    std::array<int, 6> last;                             // per string the note that still matters, -1 none
    int library, parent, way; bool fresh;
};
struct Key {
    Shape shape; std::array<int, 6> last;
    bool operator==(const Key &o) const { return shape == o.shape && last == o.last; }
};
struct Hash {
    size_t operator()(const Key &k) const {
        uint64_t h = k.shape * 0x9E3779B97F4A7C15ull;
        for (int x : k.last) { h ^= h >> 29; h = (h ^ uint32_t(x)) * 0xBF58476D1CE4E5B9ull; }
        return size_t(h ^ (h >> 32));
    }
};
bool ahead(const State &x, const State &y) {
    if (x.cost != y.cost) return x.cost < y.cost;
    if (x.shape != y.shape) return x.shape < y.shape;
    if (x.parent != y.parent) return x.parent < y.parent;
    if (x.way != y.way) return x.way < y.way;
    return x.fresh < y.fresh;
}

}  // namespace

// The steps of a piece: how to finger every onset and where a new step begins, at the least
// cost (snowsong.py says what costs what). An onset may offer several versions of its notes,
// each with what it loses against the first. Notes: pitch, how long it is wanted, weight,
// the string it must keep (fixed, or -1) and the string the arrangement gave it, used when no
// strings of their own are left (-1: then the version is left out). Keeps the `beam` best
// states after each onset, tries the `choices` best ways to play it as arranged and an eighth
// as many for each other version.
// Out, per onset: the version, whether it begins a new step, and the string of each note
// (out_string, at the chosen version's notes). Returns the cost.
KERNEL int64_t plan_steps(
    int onsets, const double *time, const int *version_at, const int *note_at, const int *loss,
    const int *pitch, const double *wanted, const double *weight, const int *fixed, const int *given,
    const int *tuning, int frets, const int *open, const int *rule_values, int new_shape, double width, int beam_size, int choices,
    int *out_version, int *out_new, int *out_string)
{
    const Rules rules{rule_values[0], rule_values[1], rule_values[2], rule_values[3], rule_values[4], rule_values[5], rule_values[6]};
    const Hand hand{open, rules};
    Placer placer(tuning, frets, hand, rules);
    struct Back { int parent, way; bool fresh; };
    std::vector<std::vector<Back>> history(onsets);
    std::vector<std::vector<Way>> played(onsets);        // the ways tried at each onset
    std::vector<Sounding> notes;                         // each kind of note once
    std::vector<int> note_id(note_at[version_at[onsets]]);
    std::vector<Used> library;
    std::vector<State> beam(1), found;
    beam[0].cost = 0; beam[0].shape = 0; beam[0].last.fill(-1); beam[0].library = -1;
    std::unordered_map<Key, int, Hash> best;
    std::vector<Way> some;
    std::vector<int64_t> costs;
    for (int t = 0; t < onsets; ++t) {
        const double now = time[t];
        const size_t first_note = notes.size();
        std::vector<Way> &ways = played[t];
        for (int v = version_at[t]; v < version_at[t + 1]; ++v) {
            const int from = note_at[v], count = note_at[v + 1] - from;
            for (int n = from; n < from + count; ++n) {
                size_t id = first_note;
                while (id < notes.size() && !(notes[id].pitch == pitch[n] && notes[id].wanted == wanted[n] && notes[id].weight == weight[n])) ++id;
                if (id == notes.size()) notes.push_back({now, wanted[n], weight[n], pitch[n]});
                note_id[n] = int(id);
            }
            some.clear();
            placer.place_notes(count, pitch + from, fixed + from, some);
            if (some.empty() && given[from] < 0) continue;
            if (some.empty()) {                          // a chord no strings are left for: as the arrangement plays it
                Way way{};
                for (int k = 0; k < count; ++k) {
                    const int s = given[from + k], fret = pitch[from + k] - tuning[s];
                    way.frets += rules.fret * fret;
                    way.shape |= held(s, fret);
                    way.strings[k] = int8_t(s);
                }
                some.push_back(way);
            }
            const size_t keep = std::min(some.size(), size_t(v == version_at[t] ? choices : (choices + 7) / 8));
            std::partial_sort(some.begin(), some.begin() + keep, some.end(), [](const Way &x, const Way &y) {
                if (x.cost != y.cost) return x.cost < y.cost;
                if (x.frets != y.frets) return x.frets < y.frets;
                return x.strings < y.strings;
            });
            for (size_t k = 0; k < keep; ++k) { some[k].version = v; some[k].cost += loss[v]; some[k].frets += loss[v]; ways.push_back(some[k]); }
        }
        if (version_at[t + 1] - version_at[t] > 1) std::stable_sort(ways.begin(), ways.end(), [](const Way &x, const Way &y) { return x.cost < y.cost; });

        best.clear();
        found.clear();
        int64_t limit = INT64_MAX;                       // what a state must not cost more than to stay among the best
        size_t checked = 0;
        for (int index = 0; index < int(beam.size()); ++index) {
            const State &b = beam[index];
            if (b.cost > limit) break;
            int64_t cut[6];                              // what a new note on each string costs, unless it is the same pitch
            int same[6];
            for (int s = 0; s < 6; ++s) {
                cut[s] = 0; same[s] = -1;
                if (b.last[s] < 0) continue;
                const Sounding &x = notes[b.last[s]];
                const double lost = x.wanted - now;
                if (now - x.time < width - 1e-9) cut[s] = rules.close;      // the key would still be down
                else if (lost > .05) { cut[s] = int64_t(std::nearbyint(rules.cut * x.weight * std::min(lost, 2.))); same[s] = x.pitch; }
            }
            const Shape strings_used = used(b.shape);
            const int64_t effort = hand.strain(b.shape);
            bool ended = false;
            int64_t end_cost = 0;
            int end_library = -1;
            for (int w = 0; w < int(ways.size()); ++w) {
                const Way &way = ways[w];
                const int *ids = note_id.data() + note_at[way.version];
                const int count = note_at[way.version + 1] - note_at[way.version];
                int64_t total = b.cost + way.frets;
                if (total > limit && !open) break;       // without a hand the ways come cheapest first
                for (int k = 0; k < count; ++k) { const int s = way.strings[k]; if (notes[ids[k]].pitch != same[s]) total += cut[s]; }
                if (total > limit) continue;
                std::array<int, 6> last = b.last;
                for (int k = 0; k < count; ++k) last[way.strings[k]] = ids[k];
                for (int s = 0; s < 6; ++s)
                    if (last[s] >= 0 && !(notes[last[s]].wanted - .05 > now || now - notes[last[s]].time < width)) last[s] = -1;
                auto put = [&](int64_t cost, Shape shape, int shapes, bool fresh) {
                    const auto at = best.emplace(Key{shape, last}, int(found.size()));
                    const State state{cost, shape, last, shapes, index, w, fresh};
                    if (at.second) found.push_back(state);
                    else if (cost < found[at.first->second].cost) found[at.first->second] = state;
                };
                int64_t harder = 1;
                if (b.shape && !((b.shape ^ way.shape) & strings_used & used(way.shape))) {      // the notes fit the step
                    const Shape grown = b.shape | way.shape;
                    harder = hand.strain(grown) - effort;
                    put(total + harder, grown, b.library, false);
                }
                if (!harder) continue;
                if (!ended) {                            // the step ends: has its shape been used already?
                    ended = true;
                    if (b.shape) {
                        bool known = false;
                        end_cost = new_shape;
                        for (int k = b.library; k >= 0; k = library[k].before) {
                            if (within(b.shape, library[k].shape)) { end_cost = 0; known = true; break; }
                            if (within(library[k].shape, b.shape)) { end_cost = 0; break; }
                        }
                        end_library = b.library;
                        if (!known) { library.push_back({b.library, b.shape}); end_library = int(library.size()) - 1; }
                    }
                }
                put(total + rules.step + end_cost + hand.strain(way.shape), way.shape, end_library, true);
            }
            if (int(found.size()) >= beam_size && found.size() > checked + checked / 4) {
                checked = found.size();
                costs.clear();
                for (const State &s : found) costs.push_back(s.cost);
                std::nth_element(costs.begin(), costs.begin() + beam_size - 1, costs.end());
                limit = costs[beam_size - 1];
            }
        }
        const size_t keep = std::min(found.size(), size_t(beam_size));
        std::partial_sort(found.begin(), found.begin() + keep, found.end(), ahead);
        beam.assign(found.begin(), found.begin() + keep);
        for (const State &s : beam) history[t].push_back({s.parent, s.way, s.fresh});
    }
    int state = 0;
    for (int t = onsets - 1; t >= 0; --t) {
        const Back &b = history[t][state];
        const Way &way = played[t][b.way];
        out_version[t] = way.version - version_at[t];
        out_new[t] = b.fresh;
        for (int k = note_at[way.version]; k < note_at[way.version + 1]; ++k) out_string[k] = way.strings[k - note_at[way.version]];
        state = b.parent;
    }
    return beam[0].cost;
}
