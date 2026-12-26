// Live probe: the C++ core (as used by the Source mod) against a REAL Minecraft dedicated server
// running the tf2bridge Fabric mod. Unlike e2e_probe (fake flat world), nothing about the world
// is assumed: spawn, terrain, blocks and mobs come from the actual game.
// Run tests/run_live.sh (starts the server with `gradlew runServer`) or point it at a running one.
#include "mc_collide.h"
#include "mc_net.h"
#include "mc_world.h"

#include <chrono>
#include <cmath>
#include <cstdio>
#include <map>
#include <set>
#include <string>
#include <thread>

using namespace mc;

static int g_fail = 0;
#define EXPECT( c, msg ) do { if ( !( c ) ) { ++g_fail; printf( "FAIL: %s\n", msg ); } else printf( "ok:   %s\n", msg ); } while ( 0 )

struct Mob { std::string type; double x = 0, y = 0, z = 0; float hp = 0, maxHp = 0; int flags = 0; int updates = 0; };

struct Probe
{
	Connection conn;
	VoxelWorld world;
	bool helloAck = false;
	int spawn[3] = { 0, 0, 0 };
	std::string dimension;
	int hurt = 0, chats = 0, acks = 0;
	std::string lastChat;
	int epoch = 0, stateDefs = 0, blockSets = 0, invPackets = 0, containerSlots = -1, timePackets = 0, statusPackets = 0;
	std::string containerType;
	std::map<int, Mob> mobs;
	std::set<int> removed;
	std::vector<std::string> hotbar;
	std::vector<std::string> sounds;

	void Pump()
	{
		std::vector<Packet> pk;
		conn.Poll( pk );
		for ( Packet &p : pk )
		{
			Reader r = p.reader();
			switch ( p.type )
			{
			case S2C_HELLO_ACK:
			{
				r.u16(); int minS = r.i32(), cnt = r.i32();
				spawn[0] = r.i32(); spawn[1] = r.i32(); spawn[2] = r.i32();
				r.str(); dimension = r.str(); epoch = r.i32(); r.u8();
				world.Reset( minS, cnt );
				helloAck = true;
				++acks;
				break;
			}
			case S2C_STATE_DEFS: world.ApplyStateDefsPacket( r ); ++stateDefs; break;
			case S2C_LIGHT: world.ApplyLightPacket( r ); break;
			case S2C_SECTION: world.ApplySectionPacket( r ); break;
			case S2C_BLOCK_SET: world.ApplyBlockSetPacket( r ); ++blockSets; break;
			case S2C_COLUMN_UNLOAD: world.ApplyUnloadPacket( r ); break;
			case S2C_COLUMN_DONE: world.ApplyColumnDonePacket( r ); break;
			case S2C_ENTITY_SPAWN:
			{
				int id = r.i32();
				Mob m; m.type = r.str(); m.x = r.f64(); m.y = r.f64(); m.z = r.f64();
				r.f32(); r.f32(); r.f32(); r.f32(); m.hp = r.f32(); m.maxHp = r.f32(); m.flags = r.u8();
				mobs[id] = m;
				break;
			}
			case S2C_ENTITY_UPDATE:
			{
				int id = r.i32();
				auto it = mobs.find( id );
				double x = r.f64(), y = r.f64(), z = r.f64();
				r.f32(); r.f32(); float hp = r.f32();
				if ( it != mobs.end() ) { it->second.x = x; it->second.y = y; it->second.z = z; it->second.hp = hp; ++it->second.updates; }
				break;
			}
			case S2C_ENTITY_REMOVE: { int id = r.i32(); removed.insert( id ); mobs.erase( id ); break; }
			case S2C_INVENTORY:
			{
				r.u16(); r.u8(); int n = r.u8();
				hotbar.clear();
				for ( int i = 0; i < n; ++i ) { std::string it = r.str(); int c = r.u8(); if ( c > 0 ) hotbar.push_back( it ); }
				++invPackets;
				break;
			}
			case S2C_CONTAINER: { r.u16(); r.i32(); containerType = r.str(); r.str(); containerSlots = r.u16(); break; }
			case S2C_TIME: ++timePackets; break;
			case S2C_PLAYER_STATUS: ++statusPackets; break;
			case S2C_SOUND: { sounds.push_back( r.str() ); break; }
			case S2C_PLAYER_HURT: ++hurt; break;
			case S2C_CHAT: { lastChat = r.str(); ++chats; break; }
			default: break;
			}
		}
	}

	template <class F> bool WaitFor( F cond, int ms )
	{
		for ( int t = 0; t < ms; t += 10 )
		{
			Pump();
			if ( cond() ) return true;
			std::this_thread::sleep_for( std::chrono::milliseconds( 10 ) );
		}
		return false;
	}
	void Sleep( int ms ) { WaitFor( [] { return false; }, ms ); }
	void Move( double x, double y, double z, float yaw = 0, float pitch = 0 )
	{
		Writer w( C2S_PLAYER_MOVE ); w.u16( 1 ).f64( x ).f64( y ).f64( z ).f32( yaw ).f32( pitch ).u8( 1 ).i32( epoch ); conn.Send( w );
	}
	bool HasSoundPrefix( const char *prefix ) const
	{
		for ( const std::string &s : sounds ) if ( s.compare( 0, strlen( prefix ), prefix ) == 0 ) return true;
		return false;
	}
};

// Server console (run_live.sh passes the server's stdin pipe)
static FILE *g_console = nullptr;
static void Console( const char *cmd )
{
	if ( !g_console ) return;
	fprintf( g_console, "%s\n", cmd );
	fflush( g_console );
}

int main( int argc, char **argv )
{
	int port = argc > 1 ? atoi( argv[1] ) : 25599;
	if ( argc > 2 ) g_console = fopen( argv[2], "w" );
	Probe p;
	p.conn.Connect( "127.0.0.1", port );
	p.WaitFor( [&] { return p.conn.GetState() == Connection::CONNECTED || p.conn.GetState() == Connection::FAILED; }, 5000 );
	EXPECT( p.conn.IsConnected(), "TCP connect to tf2bridge in a real Minecraft server" );
	if ( !p.conn.IsConnected() ) { printf( "error: %s\n", p.conn.GetError().c_str() ); return 1; }

	{ Writer w( C2S_HELLO ); w.u16( PROTOCOL_VERSION ).u8( ROLE_AUTHORITY ).str( "live-probe" ); p.conn.Send( w ); }
	EXPECT( p.WaitFor( [&] { return p.helloAck; }, 5000 ), "HELLO -> HELLO_ACK (protocol v3)" );
	EXPECT( p.world.MinY() == -64 && p.world.MaxY() == 320, "overworld height -64..320" );
	EXPECT( p.dimension == "minecraft:overworld", "dimension is the overworld" );
	printf( "      spawn %d %d %d\n", p.spawn[0], p.spawn[1], p.spawn[2] );

	// Join as a Minecraft-mode player above spawn; the server streams the area around us
	const double sx = p.spawn[0] + 0.5, sz = p.spawn[2] + 0.5;
	{ Writer w( C2S_PLAYER_JOIN ); w.u16( 1 ).str( "Heavy" ).u8( MODE_STEVE ); p.conn.Send( w ); }
	p.Move( sx, p.spawn[1] + 2, sz );
	EXPECT( p.WaitFor( [&] { return p.world.ColumnCount() >= 49 && p.world.IsColumnLoaded( FloorDiv16( p.spawn[0] ), FloorDiv16( p.spawn[2] ) ); }, 60000 ),
			"real terrain columns streamed around spawn" );
	printf( "      %d columns, %d state-def packets\n", p.world.ColumnCount(), p.stateDefs );
	EXPECT( p.WaitFor( [&] { return p.world.IsColumnComplete( FloorDiv16( p.spawn[0] ), FloorDiv16( p.spawn[2] ) ); }, 10000 ),
			"spawn column marked complete (S2C_COLUMN_DONE, v4)" );
	EXPECT( p.invPackets > 0, "hotbar sent for the joined player" );
	EXPECT( p.WaitFor( [&] { return p.timePackets > 0; }, 3000 ), "time of day streamed (once a second)" );

	// Terrain under spawn
	const int bx = p.spawn[0], bz = p.spawn[2];
	const int top = p.world.TopSolidY( bx, bz );
	const BlockDef &ground = p.world.GetDef( bx, top, bz );
	printf( "      ground at spawn: y=%d %s [%s]\n", top, ground.name.c_str(), ground.props.c_str() );
	EXPECT( top > -64 && ground.collides && ground.name.compare( 0, 10, "minecraft:" ) == 0, "solid Minecraft block under spawn decoded from STATE_DEFS" );
	const std::string step = p.world.Registry().SoundName( ground.sounds[BlockDef::SND_STEP] );
	printf( "      its step sound: %s\n", step.c_str() );
	EXPECT( step.compare( 0, 16, "minecraft:block." ) == 0 && step.size() > 21 && step.compare( step.size() - 5, 5, ".step" ) == 0,
			"block sound set (26.4 data-driven) reaches TF2 in STATE_DEFS" );
	EXPECT( p.world.SkyLight( bx, top + 3, bz ) == 15, "sky light above ground is 15" );
	int namedBlocks = 0;
	for ( int y = top; y > top - 12; --y ) if ( p.world.GetDef( bx, y, bz ).name.compare( 0, 10, "minecraft:" ) == 0 ) ++namedBlocks;
	EXPECT( namedBlocks >= 10, "column below spawn fully decoded" );

	// Player collision against real terrain
	SweepResult fall = SweepBox( p.world, Vec3d( bx + 0.5, top + 10.9, bz + 0.5 ), Vec3d( 0, -20, 0 ), Vec3d( 0.3, 0.9, 0.3 ) );
	double landed = top + 10.9 - 20 * fall.fraction - 0.9;
	printf( "      hull lands at feet y=%.3f\n", landed );
	EXPECT( fall.hit && landed >= top + 0.49 && landed <= top + 1.01, "falling player hull lands on the ground block" );

	// Stand on the ground, dig the block under our feet
	p.Move( bx + 0.5, top + 1, bz + 0.5, 0, 90 );
	p.Sleep( 300 );
	const std::string dugName = ground.name;
	int sent = 0;
	for ( ; sent < 200 && p.world.GetDef( bx, top, bz ).name == dugName; ++sent )
	{
		Writer w( C2S_DIG ); w.u16( 1 ).u8( DIG_CONTINUE ).i32( bx ).i32( top ).i32( bz ).u8( FACE_UP ); p.conn.Send( w );
		p.Sleep( 50 );
	}
	printf( "      dig took %d ticks of input\n", sent );
	EXPECT( p.world.GetDef( bx, top, bz ).name != dugName, "survival digging breaks the block (BLOCK_SET)" );

	// The drop lands at our feet; the bridged player picks it up
	p.Move( bx + 0.5, top, bz + 0.5, 0, 90 );
	EXPECT( p.WaitFor( [&] { return !p.hotbar.empty(); }, 6000 ), "dug block's item picked up into the hotbar" );
	printf( "      hotbar: %s\n", p.hotbar.empty() ? "(empty)" : p.hotbar[0].c_str() );

	// Place it back on the block next to the hole
	const int px = bx + 2, pz = bz;
	const int ptop = p.world.TopSolidY( px, pz );
	p.Move( bx + 0.5, top + 0.0, bz + 0.5, -90, 45 );
	p.Sleep( 200 );
	{ Writer w( C2S_SELECT_SLOT ); w.u16( 1 ).u8( 0 ); p.conn.Send( w ); }
	{ Writer w( C2S_USE_ON_BLOCK ); w.u16( 1 ).i32( px ).i32( ptop ).i32( pz ).u8( FACE_UP ).f32( 0.5f ).f32( 1.f ).f32( 0.5f ); p.conn.Send( w ); }
	EXPECT( p.WaitFor( [&] { return p.world.TopSolidY( px, pz ) == ptop + 1; }, 3000 ), "placing the picked-up block (USE_ON_BLOCK)" );
	printf( "      placed: %s at %d %d %d\n", p.world.GetDef( px, ptop + 1, pz ).name.c_str(), px, ptop + 1, pz );

	// Mobs: whatever the world spawned around us
	EXPECT( p.WaitFor( [&] { int living = 0; for ( auto &m : p.mobs ) if ( m.second.flags & 1 ) ++living; return living > 0; }, 30000 ),
			"real mobs mirrored (ENTITY_SPAWN)" );
	int target = -1;
	std::string type;
	std::map<std::string, int> types;
	for ( auto &m : p.mobs ) if ( ( m.second.flags & 1 ) && !( m.second.flags & 4 ) ) { types[m.second.type]++; if ( target < 0 ) { target = m.first; type = m.second.type; } }
	for ( auto &t : types ) printf( "      mob %s x%d\n", t.first.c_str(), t.second );
	p.Sleep( 2000 );
	if ( target >= 0 )
	{
		EXPECT( p.mobs.count( target ) && p.mobs[target].updates > 0, "mob position updates stream" );
		p.sounds.clear();
		// Walk next to it and hit it hard with TF damage
		for ( int i = 0; i < 20 && !p.removed.count( target ); ++i )
		{
			if ( p.mobs.count( target ) ) p.Move( p.mobs[target].x + 1.5, p.mobs[target].y, p.mobs[target].z );
			Writer w( C2S_ATTACK ); w.u16( 1 ).i32( target ).u8( ATTACK_TF_DAMAGE ).f32( 60.f ).f32( 1 ).f32( 0 ).f32( 0.4f ).u8( DMG_KIND_PROJECTILE ); p.conn.Send( w );
			p.Sleep( 150 );
		}
		EXPECT( p.WaitFor( [&] { return p.removed.count( target ) > 0; }, 4000 ), ( "TF damage kills the " + type + " (ENTITY_REMOVE)" ).c_str() );
		p.Sleep( 500 );
		std::string mobSound = "minecraft:entity." + ( type.size() > 10 ? type.substr( 10 ) : type ) + ".";
		for ( const std::string &s : p.sounds ) printf( "      sound %s\n", s.c_str() );
		EXPECT( p.HasSoundPrefix( mobSound.c_str() ), ( "its hurt/death sound forwarded (" + mobSound + "*)" ).c_str() );
	}

	// TF2 explosion carves a crater in real terrain
	const int ex = bx + 4, ez = bz + 4;
	const int etop = p.world.TopSolidY( ex, ez );
	{ Writer w( C2S_EXPLOSION ); w.u16( 1 ).f64( ex + 0.5 ).f64( etop + 0.5 ).f64( ez + 0.5 ).f32( 2.0f ); p.conn.Send( w ); }
	EXPECT( p.WaitFor( [&] { return p.world.TopSolidY( ex, ez ) < etop; }, 3000 ), "rocket explosion crater (C2S_EXPLOSION)" );

	// A second (observer) connection - what each TF2 client opens for rendering and its own UI
	{
		Probe o;
		o.conn.Connect( "127.0.0.1", port );
		o.WaitFor( [&] { return o.conn.IsConnected(); }, 5000 );
		{ Writer w( C2S_HELLO ); w.u16( PROTOCOL_VERSION ).u8( ROLE_OBSERVER ).str( "live-observer" ); o.conn.Send( w ); }
		EXPECT( o.WaitFor( [&] { return o.helloAck && o.world.IsColumnLoaded( FloorDiv16( bx ), FloorDiv16( bz ) ); }, 30000 ), "observer client also gets the terrain" );
		EXPECT( o.world.GetDef( bx, top, bz ).name == p.world.GetDef( bx, top, bz ).name, "observer sees the same edited world" );
		{ Writer w( C2S_SUBSCRIBE_SLOT ); w.u16( 1 ); o.conn.Send( w ); }
		EXPECT( o.WaitFor( [&] { return o.invPackets > 0; }, 3000 ), "subscribed observer gets its player's hotbar" );
		// The TF2 server forwards "open inventory"; the subscribed client draws the screen
		{ Writer w( C2S_OPEN_INVENTORY ); w.u16( 1 ); p.conn.Send( w ); }
		EXPECT( o.WaitFor( [&] { return o.containerSlots >= 45 && o.containerType == "inventory"; }, 3000 ), "inventory screen (45+ slots) to the subscribed client" );
		printf( "      inventory view: %d slots\n", o.containerSlots );
		{ Writer w( C2S_CONTAINER_CLOSE ); w.u16( 1 ); p.conn.Send( w ); }
		o.conn.Disconnect();
	}

	if ( g_console )
	{
		// Chat: a server message reaches TF2
		Console( "say hello from minecraft" );
		EXPECT( p.WaitFor( [&] { return p.chats > 0 && p.lastChat.find( "hello from minecraft" ) != std::string::npos; }, 3000 ), "server chat bridged to TF2 (S2C_CHAT)" );
		printf( "      chat: %s\n", p.lastChat.c_str() );

		// A hostile mob hurts the TF2 player
		const int hy = p.world.TopSolidY( bx + 6, bz ) + 1;
		p.Move( bx + 6.5, hy, bz + 0.5 );
		p.Sleep( 300 );
		char cmd[200];
		Console( "difficulty normal" );
		snprintf( cmd, sizeof( cmd ), "summon minecraft:zombie %d %d %d", bx + 7, hy, bz );
		Console( cmd );
		for ( int i = 0; i < 100 && p.hurt == 0; ++i ) { p.Move( bx + 6.5, hy, bz + 0.5 ); p.Sleep( 100 ); }
		EXPECT( p.hurt > 0, "zombie attack hurts the TF2 player (S2C_PLAYER_HURT)" );

		// Portal travel: the party follows a player to the Nether, everyone resets to the new world
		int acksBefore = p.acks, epochBefore = p.epoch;
		Console( "execute in minecraft:the_nether run tp tf1_Heavy 0 100 0" );   // bridged players are tf<slot>_<name>
		EXPECT( p.WaitFor( [&] { return p.acks > acksBefore; }, 10000 ), "dimension change re-sends HELLO_ACK" );
		EXPECT( p.dimension == "minecraft:the_nether" && p.epoch == epochBefore + 1, "party now in the Nether, epoch advanced" );
		p.Move( 0.5, 100, 0.5 );
		EXPECT( p.WaitFor( [&] { return p.world.ColumnCount() >= 25; }, 30000 ), "Nether terrain streamed" );
		int netherBlocks = 0;
		for ( int y = 0; y < 128; ++y ) { const std::string &n = p.world.GetDef( 0, y, 0 ).name; if ( n == "minecraft:netherrack" || n == "minecraft:bedrock" ) ++netherBlocks; }
		EXPECT( netherBlocks > 5, "Nether blocks (netherrack/bedrock) decoded" );
	}

	{ Writer w( C2S_PLAYER_LEAVE ); w.u16( 1 ); p.conn.Send( w ); }
	p.Sleep( 200 );
	printf( "bytes in %llu, out %llu\n", (unsigned long long)p.conn.BytesIn(), (unsigned long long)p.conn.BytesOut() );
	p.conn.Disconnect();
	printf( g_fail ? "LIVE FAILED (%d)\n" : "LIVE PASSED\n", g_fail );
	return g_fail ? 1 : 0;
}
