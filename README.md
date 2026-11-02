# Backend study

## OLTP SCHEMA

```mermaid
erDiagram
    %% 1. PRODUCT & MEASUREMENT MASTER DATA
    COMMODITY {
        int id PK
        string name
        datetime created_at
        datetime updated_at
    }
    UNIT_OF_MEASURE {
        int id PK
        string code
        string description
        datetime created_at
        datetime updated_at
    }
    PRODUCT {
        int id PK
        int commodity_id FK
        int default_unit_id FK
        string name
        string grade_code
        string ticker
        datetime created_at
        datetime updated_at
    }

    %% 2. PARTIES & LOCATIONS MASTER DATA
    COUNTERPARTY {
        int id PK
        string name
        string type
        string status
        datetime created_at
        datetime updated_at
    }
    CARRIER {
        int id PK
        string name
        string contact_info
        datetime created_at
        datetime updated_at
    }
    LOCATION {
        int id PK
        string name
        string region
        float capacity
        datetime created_at
        datetime updated_at
    }

    %% 3. TRANSPORT MASTER DATA
    TRANSPORT_MODE {
        int id PK
        string name
        datetime created_at
        datetime updated_at
    }
    TRANSPORT_ASSET {
        int id PK
        int transport_mode_id FK
        string name
        string registration_number
        float capacity
        datetime created_at
        datetime updated_at
    }

    %% 4. TRANSACTIONAL DATA (EVENTS - APPEND ONLY)
    TRADE {
        int id PK
        int product_id FK
        int counterparty_id FK
        date trade_date
        string direction
        float quantity
        float price_per_unit
        datetime created_at
    }
    SHIPMENT {
        int id PK
        int transport_asset_id FK
        int carrier_id FK
        int origin_location_id FK
        int destination_location_id FK
        date estimated_arrival
        date actual_arrival
        datetime created_at
    }
    DELIVERY {
        int id PK
        int trade_id FK
        int location_id FK
        int shipment_id FK
        float delivered_quantity
        date delivery_date
        string status
        datetime created_at
    }

    %% 5. SYSTEM & SECURITY DATA
    USER {
        int id PK
        string username
        string hashed_password
        boolean is_active
        datetime created_at
        datetime updated_at
    }

    %% RELATIONSHIPS
    
    %% Product Hierarchy
    COMMODITY ||--o{ PRODUCT : "contains"
    UNIT_OF_MEASURE ||--o{ PRODUCT : "measures"
    
    %% Financial/Trade Flows
    PRODUCT ||--o{ TRADE : "traded in"
    COUNTERPARTY ||--o{ TRADE : "executes"
    TRADE ||--o{ DELIVERY : "fulfilled by"
    
    %% Logistics Flows
    TRANSPORT_MODE ||--o{ TRANSPORT_ASSET : "categorizes"
    TRANSPORT_ASSET ||--o{ SHIPMENT : "performs"
    CARRIER ||--o{ SHIPMENT : "operates"
    LOCATION ||--o{ SHIPMENT : "originates at"
    LOCATION ||--o{ SHIPMENT : "destined for"
    
    %% The Bridge: Fulfillment
    SHIPMENT ||--o{ DELIVERY : "transports"
    LOCATION ||--o{ DELIVERY : "delivered to"