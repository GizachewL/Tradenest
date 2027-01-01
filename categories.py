"""Marketplace categories and their types. Add or rename entries here."""
CATEGORIES = {
    "vehicles": ("🚗", "Vehicles", ["Cars", "Motorcycles", "Trucks & buses", "Bicycles", "Spare parts", "Other vehicles"]),
    "property": ("🏠", "Property", ["House for sale", "House for rent", "Land", "Office & shop", "Rooms & short stay"]),
    "electronics": ("💻", "Electronics", ["Phones", "Computers", "TV & audio", "Cameras", "Accessories"]),
    "home": ("🛋️", "Home & garden", ["Furniture", "Appliances", "Kitchenware", "Decor", "Tools & garden"]),
    "fashion": ("👗", "Fashion", ["Women's clothing", "Men's clothing", "Shoes", "Bags", "Jewellery & watches", "Traditional wear"]),
    "beauty": ("💄", "Health & beauty", ["Cosmetics", "Hair care", "Fitness equipment", "Personal care"]),
    "kids": ("🧸", "Baby & kids", ["Clothing", "Toys", "Strollers & furniture", "School supplies"]),
    "books": ("📚", "Books & learning", ["Books", "Courses", "Papers & guides", "Musical instruments"]),
    "sports": ("⚽", "Sports & hobbies", ["Sports gear", "Outdoor", "Art & crafts", "Collectibles"]),
    "farm": ("🌾", "Agriculture & food", ["Crops & grain", "Coffee & spices", "Livestock", "Farm equipment", "Packaged food"]),
    "business": ("🏭", "Business & industry", ["Machinery", "Building materials", "Office equipment", "Wholesale"]),
    "rentals": ("🔑", "Rentals", ["Equipment", "Vehicles for hire", "Event items", "Clothing hire", "Other rentals"]),
    "barter": ("🔄", "Barter & swap", ["Swap goods", "Swap services"]),
    "digital": ("💾", "Digital products", ["Software", "Templates", "Design & media", "E-books"]),
    "services": ("🛠️", "Services", ["Repairs", "Construction", "Transport", "Tech & design", "Tutoring", "Events", "Other services"]),
    "jobs": ("💼", "Jobs", ["Full time", "Part time", "Freelance", "Internship"]),
    "other": ("📦", "Everything else", ["Pets", "Antiques", "Other"]),
}
BUSINESS_TYPES = ["Individual buyer", "Individual seller", "Supplier", "Manufacturer", "Wholesaler", "Distributor",
                  "Retailer", "Importer or exporter", "Trader or broker", "Service provider", "Farmer or cooperative",
                  "Artisan or craft maker", "Contractor", "Company or organization", "NGO or government", "Other"]
CONDITIONS = ["New", "Like new", "Used", "For parts", "Not applicable"]
CURRENCIES = ["ETB", "KES", "USD", "EUR"]
UNITS = ["piece", "set", "pair", "box", "kg", "quintal", "tonne", "litre", "metre", "square metre", "hour", "day", "month", "job"]
